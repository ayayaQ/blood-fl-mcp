#!/usr/bin/env python3
"""Offline FL Studio 26 fixtures. No installed FL Studio, instruments or songs needed."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from test_arrangement import call, event, EXTENDED, SEED_NOTE, ROOT
from test_audio import riff


def wrapped(kind, count, data):
    return (b'FLhd' + struct.pack('<IHHH', 6, kind, count, 96) + b'FLdt'
            + struct.pack('<I', len(data)) + data)


def channel(ch, insert):
    kind = 2 if ch == 5 else 0
    data = (event(64, ch) + event(21, kind) + event(201, "Keys" if kind else "")
            + event(212, bytes(52)) + event(203, "Keys" if kind else "Kick")
            + event(155, 0) + event(128, 0) + event(41, 1))
    if kind:
        data += event(213, b'saved instrument state')
    data += (event(0, 1) + event(104, insert) + event(219, bytes(24)) + event(221, bytes(9))
             + event(215, bytes(168)) + event(132, 0) + event(145, 0) + event(143, 10))
    if not kind:
        data += event(196, "Kick.wav")
    return data + event(170, 0xffffffff) + event(51, 0)


def desk():
    rows = b''
    params = b''
    for i in range(11):
        rows += event(42, 0) + event(236, bytes(12)) + event(53, 2)
        rows += event(98, 0) + event(98, 1) + event(235, bytes([int(i > 0)]))
        for control, value in [(0x1f00, 1), (0x1f01, 12800), (0x1fc0, 12800),
                               (0x1fc1, 0), (0x1fc2, 0)]:
            params += struct.pack('<III', 0, ((0x7000 + i*64) << 16) + control, value)
    return rows + event(225, params)


def clip(tick, id_):
    row = bytearray(88)
    struct.pack_into('<IHHIH', row, 0, tick, 20480, 20481, 384, 499)
    struct.pack_into('<H', row, 18, 64)
    struct.pack_into('<II', row, 28, 384, id_)
    return row


def song():
    notes = struct.pack('<IHHIHH8B', 0, 16384, 5, 48, 65, 0, 120, 0, 64, 0, 64, 90, 128, 128)
    data = (event(199, b"26.2.3.5744\0") + event(169, 15) + event(9, 1) + event(156, 130000)
            + event(17, 4) + event(18, 4) + event(216, b"") + event(65, 1) + SEED_NOTE
            + event(65, 2) + event(224, notes) + channel(0, 1) + channel(5, 6) + EXTENDED
            + event(99, 0) + event(241, 'Main') + event(36, 0) + event(233, clip(0, 1) + clip(384, 2))
            + event(238, bytes(12)+b'\x01'+bytes(57)) + event(43, 0) + event(100, 0) + desk())
    return wrapped(0, 2, data)


def preset(plugin, state, legacy=False):
    text = plugin.encode('ascii') + b'\x00' if legacy else plugin
    return wrapped(48, 1, event(199, b"12.1\0") + event(201, text)
                   + event(212, bytes(52)) + event(213, state))


class Editing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / 'Session 🎚.flp'
        self.src.write_bytes(song())
        self.dst = self.dir / 'Version.flp'
        self.base = {'source': str(self.src)}
        self.clone = dict(op='clone', channel=5, name='Chords', insert=7)
        self.auto = dict(op='automation', insert=6, target='mixer_volume', name='Fade',
                         track=4, bar=1, points=[[0, .8], [2.125, .75], [8, 0]])

    def preview(self, operations, fail=False, **fields):
        return call('fl_preview_edit', dict(self.base, operations=operations, **fields), fail)

    def write(self, operations, **fields):
        data = self.preview(operations, **fields)
        self.assertFalse(data['written'])
        result = call('fl_write_edit', dict(self.base, operations=operations, **fields,
                      destination=str(self.dst), preview_id=data['preview_id']))
        self.assertTrue(result['written'])
        self.assertEqual(self.src.read_bytes(), song())
        self.assertIn(EXTENDED, self.dst.read_bytes())
        self.assertEqual(result['destination_sha256'], hashlib.sha256(self.dst.read_bytes()).hexdigest())
        return result

    def test_remap_slide_and_expression(self):
        ops = [self.clone, dict(op='remap', patterns=[2], channel=5, to_channel=6, transpose=2),
               dict(op='notes', mode='append', pattern=2, notes=[[6, 1, 72, 75, .5, 1, -40, 104]])]
        result = self.write(ops, pattern=2)
        self.assertEqual(result['channels'][-1]['mixer_track'], 7)
        self.assertEqual(result['notes'], [[6, 0, 67, 90, 2], [6, 1, 72, 75, .5]])
        self.assertEqual(result['note_details'][1], dict(index=1, slide=True, fine_cents=-40, pan=104, tick=24))
        self.assertEqual(self.dst.read_bytes().count(b'saved instrument state'), 2)
        observed = call('fl_project', dict(source=str(self.dst), pattern=2))
        self.assertEqual(observed['note_details'], result['note_details'])

    def test_selective_deletion_and_empty_block(self):
        add = dict(op='notes', mode='append', pattern=1, notes=[[0, 2, 61, 105, 0], [5, 1, 75, 84, 2]])
        delete = dict(op='notes', mode='delete', pattern=1, channel=0, start_step=1, end_step=3)
        result = self.preview([add, delete], pattern=1)
        self.assertEqual(result['notes'], [[0, 0, 60, 100, 0], [5, 1, 75, 84, 2]])
        result = self.preview([dict(op='notes',mode='delete',pattern=1), add], pattern=1)
        self.assertEqual(len(result['notes']), 2)

    def test_humanization_repeatability(self):
        row = dict(op='notes', mode='replace', pattern=1,
                   notes=[[0, i, 60, 96, 0] for i in range(16)])
        swing = dict(op='humanize', patterns=[1], channel=0, swing=.5, seed=99, velocity=8)
        a = self.preview([row, swing],pattern=1)
        b = self.preview([row, swing],pattern=1)
        self.assertEqual(a, b)
        self.assertNotEqual(a['preview_id'], self.preview([row,dict(swing,seed=100)])['preview_id'])
        self.assertEqual(a['note_details'][1]['tick'], 30)
        self.assertEqual(a['notes'][1][4], 1)
        self.assertTrue(all(88<=n[3]<=104 for n in a['notes']))

    def test_clips_are_edited_in_order(self):
        ops = [dict(op='clip', mode='copy', clip=1, track=2, bar=3.5, bars=.5),
               dict(op='clip', mode='move', clip=0, track=3, bar=4, pattern=2),
               dict(op='clip', mode='update', clip=1, muted=True),
               dict(op='clip', mode='delete', clip=0),
               dict(op='add_clip', track=1, bar=1, pattern=2, bars=2)]
        result = self.write(ops)
        self.assertEqual([c['bar'] for c in result['clips']], [1,3.5,4])
        self.assertTrue(result['clips'][1]['muted'])
        self.assertEqual(result['clips'][-1]['pattern'],2)
        self.assertEqual(result['arrangement_count'],1)
        self.assertIn('overlap', self.preview([dict(ops[0],bar=1,track=1)],True))

    def test_automation_links_ducking_and_point_pages(self):
        duck = dict(op='duck', channel=0, insert=5, name='Key', track=5, bar=1, bars=2,
                    depth=.25, release_beats=.5)
        x = self.write([self.auto, duck])
        self.assertEqual(x['changes'][1]['triggers'],2)
        self.assertEqual(x['channels'][-2]['automation_points'],3)
        self.assertEqual(x['clip_count'],4)
        a = call('fl_automation',dict(source=str(self.dst),channel=6,start=1,limit=1))
        self.assertEqual(a['points'],[[2.125,.75]])
        self.assertEqual(a['links'][0]['insert'],6)
        b = call('fl_automation',dict(source=str(self.dst),channel=7))
        self.assertAlmostEqual(b['points'][0][1],.6)
        self.assertEqual(b['points'][1],[.5,.8])
        self.assertEqual(b['points'][-1],[8,.8])
        self.assertIn('link', self.preview([self.auto,dict(self.auto,track=5)],True))

    def test_route_levels_and_feedback(self):
        bus = dict(op='route', mode='bus', sources=[1,2,3,4], insert=7)
        send = dict(op='route', mode='send', sources=[2,4], insert=8,level=.4)
        key = dict(op='route', mode='sidechain', sources=[1], insert=5)
        mix = dict(op='mix',insert=7,name='Drum bus',volume=.72,pan=-.25,separation=.5)
        self.write([bus,send,key,mix])
        rows = call('fl_saved_mixer',dict(source=str(self.dst)))['tracks']
        self.assertEqual(rows[1]['outputs'],[dict(track=5,level=0,sidechain=True),
                                             dict(track=7,level=.8,sidechain=False)])
        self.assertEqual(rows[2]['outputs'][-1]['level'],.4)
        self.assertEqual([rows[7][k] for k in ['name','volume','pan','separation']],['Drum bus',.72,-.25,.5])
        self.assertIn('feedback', self.preview([bus,dict(send,sources=[7],insert=2)],True))
        self.assertIn('Master', self.preview([dict(bus,sources=[1],mode='off',insert=0)],True))
        self.assertIn('itself', self.preview([dict(bus,insert=1)],True))
        self.assertIn('unambiguous',self.preview([send,dict(op='sidechain',insert=8,slot=0,trigger=1)],True))

    def test_curve_replacement_keeps_the_link_and_clip(self):
        change=dict(op='curve',channel=6,points=[[0,.45],[1,.72],[3,.72],[8,.55]])
        original=self.preview([self.auto])
        result=self.write([self.auto,change])
        self.assertEqual(result['clips'],original['clips'])
        read=call('fl_automation',dict(source=str(self.dst),channel=6))
        self.assertEqual(read['points'],change['points'])
        self.assertEqual(read['links'][0]['target'],'mixer_volume')
        self.assertEqual(read['links'][0]['insert'],6)
        self.preview([self.auto,dict(change,points=[[0,.9],[4,0]])],True)
        self.preview([dict(change,channel=5)],True)

    def test_load_sound_effect_and_change_detection(self):
        wav=self.dir/'snare.wav'
        wav.write_bytes(riff(1,16,1,48000,bytes(400)))
        instrument=self.dir/'Generators'/'Tone.fst'
        instrument.parent.mkdir()
        instrument.write_bytes(preset("Tone",b'first sound',True))
        fx=self.dir/'Effects'/'Room.fst'
        fx.parent.mkdir()
        fx.write_bytes(preset("Fruity Reeverb 2",struct.pack('<I',10000)+b'\x01'*54))
        ops=[dict(op='load_sample',path=str(wav),name='Snare',insert=2),
             dict(op='load_instrument',path=str(instrument),name='Synth',insert=3),
             dict(op='load_effect',path=str(fx),insert=8,slot=0,wet_only=True),
             dict(op='mix',insert=8,slot=0,enabled=False,mix=.625)]
        first=self.preview(ops)
        wav.write_bytes(riff(1,16,1,48000,b'\x01'*400))
        self.assertNotEqual(first['preview_id'],self.preview(ops)['preview_id'])
        wav.write_bytes(riff(1,16,1,48000,bytes(400)))
        instrument.write_bytes(preset("Tone",b'changed sound'))
        call('fl_write_edit',dict(self.base,operations=ops,preview_id=first['preview_id'],
             destination=str(self.dst)),True)
        self.assertFalse(self.dst.exists())
        result=self.write(ops)
        self.assertEqual(result['channels'][-2]['sample'],str(wav))
        self.assertEqual(result['channels'][-1]['plugin'],'Tone')
        self.assertIn(b'changed sound',self.dst.read_bytes())
        fx_info=call('fl_saved_mixer',dict(source=str(self.dst),start=8,limit=1))['tracks'][0]
        self.assertEqual(fx_info['effects'],[dict(slot=0,plugin='Fruity Reeverb 2',enabled=False,mix=.625)])
        self.assertIn("occupied",self.preview(ops+[ops[2]],True))
        self.preview([dict(ops[1],path=str(fx))],True)
        self.preview([dict(ops[0],path=str(self.src))],True)
        link=self.dir/'link.wav'
        link.symlink_to(wav)
        self.preview([dict(ops[0],path=str(link))],True)
        call('fl_library',dict(kind='unknown'),True)
        self.assertEqual(call('fl_library',dict(query='blood_nonexistent_294188',limit=1))['items'],[])

    def test_preview_guards_and_external_edits(self):
        score=self.dir/'program.edits.json'
        score.write_text(json.dumps([self.clone]))
        a=dict(self.base,edits_file=str(score))
        p=call('fl_preview_edit',a)
        self.assertEqual(p['preview_id'],self.preview([self.clone])['preview_id'])
        args=dict(a,preview_id=p['preview_id'],destination=str(self.dst))
        score.write_text(json.dumps([dict(self.clone,name='Changed')]))
        self.assertIn('Stale',call('fl_write_edit',args,True))
        self.assertFalse(self.dst.exists())
        score.write_text(json.dumps([self.clone]))
        self.src.write_bytes(song().replace(b'saved instrument state',b'saved instrument statE'))
        call('fl_write_edit',args,True)
        self.src.write_bytes(song())
        self.dst.symlink_to(self.src)
        call('fl_write_edit',args,True)
        self.assertTrue(self.dst.is_symlink())
        self.assertEqual(self.src.read_bytes(),song())
        call('fl_write_edit',dict(args,destination=str(self.src)),True)
        call('fl_preview_edit',dict(a,operations=[self.clone]),True)
        call('fl_audition_edit',a,True)
        call('fl_render_stem',dict(self.base,scope='channel',ids=[5]),True)

    def test_checkpoint_verified_recovery_and_no_overwrite(self):
        cp=call('fl_checkpoint',self.base)
        second=call('fl_checkpoint',self.base)
        self.assertTrue(cp['verified'])
        self.assertNotEqual(cp['destination'],second['destination'])
        self.assertTrue(second['destination'].endswith('002.flp'))
        args=dict(source=cp['destination'],expected_sha256=cp['source_sha256'])
        recovered=call('fl_restore_checkpoint',args)
        self.assertEqual(Path(recovered['destination']).read_bytes(),song())
        call('fl_restore_checkpoint',dict(args,destination=str(self.src)),True)
        call('fl_restore_checkpoint',dict(args,expected_sha256='0'*64),True)
        call('fl_open_project',dict(args,expected_session='stale'),True)
        self.assertEqual(self.src.read_bytes(),song())

    def test_invalid_programs_fail_without_publication(self):
        note=dict(op='notes',mode='append',pattern=1,notes=[[5,2,60,60,1]])
        cases=[dict(op='arbitrary'),dict(self.clone,extra=1),dict(self.clone,channel=3),
               dict(self.auto,points=[[1,.1],[2,1]]),dict(self.auto,points=[[0,0],[1,1.5]]),
               dict(self.auto,points=[[0,.5],[.00001,.9]]),dict(self.auto,target='unsupported'),
               dict(self.auto,insert=200),dict(op='mix',insert=2,slot=0,mix=1),
               dict(op='clip',clip=1,mode='delete',track=1),dict(op='clip',clip=2,mode='delete'),
               dict(op='notes',mode='delete',pattern=1,channel=5),
               dict(note,notes=[[5,1,128,93,1]]),dict(note,notes=[[0,.25,80,100,0]]),
               dict(note,notes=[[5,1,48,80,0,1]]),dict(note,notes=[[0,8,63,86,1,0,7]]),
               dict(note,notes=[[0,0,62,86,0]]),dict(note,notes=[[55,0,62,86,1]]),
               dict(op='humanize',patterns=[1],velocity=-1),dict(op='humanize',patterns=[1],swing='x'),
               dict(op='remap',channel=0,to_channel=0,patterns=[1]),dict(op='remap',channel=5,to_channel=0,patterns=[1])]
        for op in cases:
            with self.subTest(item=op):
                self.preview([op],True)
        self.assertEqual(list(self.dir.iterdir()),[self.src])

    def test_public_examples_in_sequence(self):
        # Model six rack channels routed to inserts 1..6, with only Pattern 1 in use.
        data = song()[22:]
        data = data[:data.index(event(65, 2))] + b''.join(channel(i, i+1) for i in range(6)) + data[data.index(EXTENDED):]
        source = wrapped(0, 6, data)
        self.src.write_bytes(source)
        folder = ROOT / 'examples'
        arranged, mixed = self.dir / 'Arranged.flp', self.dir / 'Mixed.flp'
        args = dict(self.base, score_file=str(folder / 'demo.score.json'))
        preview = call('fl_preview_arrangement', args)
        call('fl_write_arrangement', dict(args, preview_id=preview['preview_id'], destination=str(arranged)))
        for src, dst, edits in [(arranged, mixed, 'demo-mix'), (mixed, self.dst, 'demo-duck')]:
            args = dict(source=str(src), edits_file=str(folder / (edits + '.edits.json')))
            preview = call('fl_preview_edit', args)
            result = call('fl_write_edit', dict(args, preview_id=preview['preview_id'], destination=str(dst)))
            self.assertTrue(result['written'])
        self.assertEqual(result['changes'][0]['triggers'], 140)
        rows = call('fl_saved_mixer', dict(source=str(self.dst)))['tracks']
        self.assertEqual(rows[7]['name'], 'Drum bus')
        for row in rows[1:5]:
            self.assertEqual(row['outputs'], [dict(track=7, level=.8, sidechain=False)])
        curve = call('fl_automation', dict(source=str(self.dst), channel=6))
        self.assertEqual(curve['links'][0]['insert'], 5)
        self.assertAlmostEqual(curve['points'][0][1], .72)
        self.assertEqual(self.src.read_bytes(), source)

    def test_guide_examples_have_named_operations(self):
        result=call("fl_edit_guide",{})
        kinds={i['op'] for i in result['operations']}
        for i in result['operations']:
            self.assertEqual(i['op'],i['example']['op'])
        for p in (ROOT/'examples').glob('*.edits.json'):
            self.assertTrue(all(i['op'] in kinds for i in json.loads(p.read_text())))


if __name__ == '__main__':
    unittest.main()
