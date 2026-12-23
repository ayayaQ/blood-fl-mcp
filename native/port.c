// CoreMIDI glue for the Blood server, MIDI 1.0 SysEx, non-commercial ID 0x7D.
// Each packet is at most 212 bytes. Reassemble even when CoreMIDI splits
// messages or delivers several in one packet. No allocation on the MIDI thread.
#include <CoreFoundation/CoreFoundation.h>
#include <CoreMIDI/CoreMIDI.h>
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <unistd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { MAX_REQUEST = 32768, CHUNK = 192, HEADER = 19, FRAME = HEADER + CHUNK + 1, MAX_REPLY = 65535 };
static MIDIClientRef client;
static MIDIEndpointRef source, destination;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ready = PTHREAD_COND_INITIALIZER;
static uint8_t frame[FRAME], reply[MAX_REPLY];
static char tag[9];
static size_t used, length;
static unsigned sequence;
static int waiting;

static void consume(uint8_t b) {
    if (b == 0xf0) { used = 0; frame[used++] = b; return; }
    if (!used || b >= 0xf8) return;
    if (used == sizeof(frame)) { used = 0; return; }
    frame[used++] = b;
    if (b != 0xf7) return;
    size_t n = used;
    used = 0;
    if (!waiting || n <= HEADER + 1 || memcmp(frame, "\xf0\x7d" "BF1R", 6) ||
        memcmp(frame + 6, tag, 8) || (frame[18] != '+' && frame[18] != '.')) return;
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < 4; i++)
        if (frame[17-i] != hex[(sequence >> (4*i)) & 15]) return;
    size_t size = n - HEADER - 1;
    if (length + size > MAX_REPLY) return;
    memcpy(reply + length, frame + HEADER, size);
    length += size;
    sequence++;
    if (frame[18] == '.') {
        waiting = 0;
        pthread_cond_signal(&ready);
    }
}

static void receive(const MIDIPacketList *packets, void *ref, void *src) {
    (void)ref; (void)src;
    pthread_mutex_lock(&lock);
    const MIDIPacket *p = &packets->packet[0];
    for (UInt32 i = 0; i < packets->numPackets; i++) {
        for (UInt16 j = 0; j < p->length; j++) consume(p->data[j]);
        p = MIDIPacketNext(p);
    }
    pthread_mutex_unlock(&lock);
}

static void identify(MIDIEndpointRef endpoint, SInt32 id) {
    MIDIObjectSetIntegerProperty(endpoint, kMIDIPropertyUniqueID, id);
    MIDIObjectSetStringProperty(endpoint, kMIDIPropertyDisplayName, CFSTR("Blood FL MCP"));
}

static int ensure_ports(void) {
    if (source) return 0;
    const CFStringRef name = CFSTR("Blood FL MCP");
    if (!client && MIDIClientCreate(name, NULL, NULL, &client)) return -1;
    if (!destination) {
        if (MIDIDestinationCreate(client, name, receive, NULL, &destination)) return -1;
        identify(destination, 0x42464d44);
    }
    if (MIDISourceCreate(client, name, &source)) return -1;
    identify(source, 0x42464d43);
    return 0;
}

static int transmit(const uint8_t *data, size_t n) {
    for (unsigned seq = 0; n; seq++) {
        uint8_t bytes[FRAME];
        int last = n <= CHUNK;
        size_t count = last ? n : CHUNK;
        snprintf((char *)bytes, sizeof(bytes), "\xf0\x7d" "BF1Q%s%04x%c",
                 tag, seq, last ? '.' : '+');
        memcpy(bytes + HEADER, data, count);
        bytes[HEADER + count] = 0xf7;
        MIDIPacketList list;
        MIDIPacket *p = MIDIPacketListInit(&list);
        if (!MIDIPacketListAdd(&list, sizeof(list), p, 0, HEADER + count + 1, bytes)
            || MIDIReceived(source, &list)) return -1;
        data += count;
        n -= count;
    }
    return 0;
}

// One synchronous request at a time. Never retransmit an unconfirmed edit.
static int32_t roundtrip(const uint8_t *data, size_t n, uint8_t *out, size_t cap) {
    if (!n || n > MAX_REQUEST || cap < MAX_REPLY) return -3;
    for (size_t i = 0; i < n; i++) if (data[i] >= 128) return -3;
    if (ensure_ports()) return -1;
    struct timespec until;
    clock_gettime(CLOCK_REALTIME, &until);
    if (n == 1 && *data == '?') {
        until.tv_nsec += 150000000;
        until.tv_sec += until.tv_nsec / 1000000000;
        until.tv_nsec %= 1000000000;
    } else {
        until.tv_sec += 3;
    }
    pthread_mutex_lock(&lock);
    snprintf(tag, sizeof(tag), "%08x", arc4random());
    length = sequence = used = 0;
    waiting = 1;
    pthread_mutex_unlock(&lock);
    int rc = transmit(data, n);
    pthread_mutex_lock(&lock);
    while (!rc && waiting) {
        if (pthread_cond_timedwait(&ready, &lock, &until)) rc = -2;
    }
    waiting = 0;
    if (!rc) {
        memcpy(out, reply, length);
        rc = (int)length;
    }
    pthread_mutex_unlock(&lock);
    return rc;
}

// Codex can start independent stdio processes. The first owns the endpoints.
// Other processes use a per-user local Mach port. No daemon or network listener.
// Serialize whole SysEx messages, including multipart responses.
static pthread_mutex_t turn = PTHREAD_MUTEX_INITIALIZER;
static CFMessagePortRef owner, peer;

static CFDataRef forward(CFMessagePortRef port, SInt32 op, CFDataRef data, void *ctx) {
    (void)port; (void)ctx;
    if (op != 1 || !data || CFDataGetLength(data) > MAX_REQUEST) return NULL;
    uint8_t buf[MAX_REPLY];
    pthread_mutex_lock(&turn);
    int32_t n = roundtrip(CFDataGetBytePtr(data), (size_t)CFDataGetLength(data), buf, sizeof(buf));
    pthread_mutex_unlock(&turn);
    if (n <= 0) return NULL;
    return CFDataCreate(NULL, buf, n);
}

int32_t fl_midi_ensure(void) {
    if (owner) return ensure_ports();
    if (peer && CFMessagePortIsValid(peer)) return 0;
    if (peer) { CFRelease(peer); peer = NULL; }
    CFStringRef endpoint = CFStringCreateWithFormat(NULL, NULL,
        CFSTR("local.blood-fl-mcp.v1.%u"), (unsigned)geteuid());
    peer = CFMessagePortCreateRemote(NULL, endpoint);
    if (!peer) {
        owner = CFMessagePortCreateLocal(NULL, endpoint, forward, NULL, NULL);
        if (!owner) peer = CFMessagePortCreateRemote(NULL, endpoint);
    }
    CFRelease(endpoint);
    if (peer) return 0;
    if (!owner) return -1;
    int rc = ensure_ports();
    dispatch_queue_t queue = dispatch_queue_create("local.blood-fl-mcp.midi", DISPATCH_QUEUE_SERIAL);
    CFMessagePortSetDispatchQueue(owner, queue);
    dispatch_release(queue);
    return rc;
}

int32_t fl_midi_exchange(const uint8_t *data, size_t n, uint8_t *out, size_t cap) {
    if (!n || n > MAX_REQUEST || cap < MAX_REPLY) return -3;
    if (fl_midi_ensure()) return -1;
    if (owner) {
        pthread_mutex_lock(&turn);
        int32_t result = roundtrip(data, n, out, cap);
        pthread_mutex_unlock(&turn);
        return result;
    }
    CFDataRef request = CFDataCreate(NULL, data, n), result = NULL;
    SInt32 status = CFMessagePortSendRequest(peer, 1, request, 0.3, 3.5,
                                             kCFRunLoopDefaultMode, &result);
    CFRelease(request);
    int32_t rc = -2;
    if (status == kCFMessagePortSuccess && result) {
        CFIndex count = CFDataGetLength(result);
        if (count > 0 && (size_t)count <= cap) {
            memcpy(out, CFDataGetBytePtr(result), count);
            rc = (int32_t)count;
        }
    } else if (status != kCFMessagePortSuccess) {
        CFMessagePortInvalidate(peer);
    }
    if (result) CFRelease(result);
    return rc;
}
