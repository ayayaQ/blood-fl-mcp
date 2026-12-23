#!/usr/bin/env python3
"""Reference tones and comparisons over real MCP messages, without FL Studio."""
import base64
import io
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import wave

from test_audio import riff, SERVER
from test_arrangement import call


def tone(rate=48000, hz=1000, level=-23, channels=2, seconds=1, invert=False):
    amp=10**(level/20)
    pcm=bytearray()
    for i in range(round(seconds*rate)):
        x=round(32767*amp*math.sin(2*math.pi*hz*i/rate))
        pcm.extend(struct.pack('<h',x))
        if channels==2:
            pcm.extend(struct.pack('<h',-x if invert else x))
    return riff(1,16,channels,rate,pcm)


class MeterTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.a,self.b=self.root/'A.wav',self.root/'B.wav'
        self.single=dict(wav=str(self.a))
        self.pair=dict(self.single,reference=str(self.b))

    def meter(self, **kwargs):
        return call('fl_meter_audio',dict(self.single,**kwargs))['a']

    def mask(self, **kwargs):
        return call('fl_check_masking',dict(self.pair,**kwargs))

    def test_reference_tone_rate_and_phase(self):
        for rate in (24000,44100,48000,96000):
            self.a.write_bytes(tone(rate=rate,invert=True))
            a=self.meter()
            self.assertAlmostEqual(a['integrated_lufs'],-23,delta=.07)
            self.assertAlmostEqual(a['dominant_hz'][0],1000,delta=.25)
            self.assertAlmostEqual(a['bands'][5]['rms_dbfs'],-26.01,delta=.03)
            self.assertAlmostEqual(a['true_peak_dbtp'],-23,delta=.1)
            self.assertEqual(a['blocks'],7)
            self.assertEqual(a['gated_blocks'],7)
            self.assertIsNone(a['max_short_term_lufs'])
        self.a.write_bytes(tone(channels=1,seconds=3.5))
        a=self.meter(tempo_bpm=120,start_bar=1)
        self.assertAlmostEqual(a['integrated_lufs'],-26.01,delta=.05)
        self.assertAlmostEqual(a['max_short_term_lufs'],-26.01,delta=.05)

    def test_intersample_overload(self):
        # 12 kHz at 48 kHz, phase shifted 45 degrees. All sampled amplitudes
        # stay below 1 but the reconstructed sinusoid crosses full scale.
        samples=struct.pack('<hhhh',26000,26000,-26000,-26000)*12000
        self.a.write_bytes(riff(1,16,1,48000,samples))
        m=self.meter()
        self.assertLess(m['sample_peak_dbfs'],-1.8)
        self.assertTrue(m['over_0_dbtp'])
        self.assertGreater(m['true_peak_dbtp'],.5)

    def test_short_quiet_and_silent(self):
        self.a.write_bytes(tone(seconds=.25))
        self.b.write_bytes(riff(1,16,2,48000,bytes(192000)))
        self.assertIsNone(self.meter()['integrated_lufs'])
        b=call('fl_meter_audio',dict(wav=str(self.b)))['a']
        self.assertIsNone(b['true_peak_dbtp'])
        self.assertIsNone(b['integrated_lufs'])
        self.assertEqual(b['dominant_hz'],[])
        self.assertFalse(call('fl_compare_audio',self.pair)['matched'])
        self.a.write_bytes(tone(level=-76))
        self.assertIsNone(self.meter()['integrated_lufs'])
        self.assertEqual(self.mask()['hotspots'],[])
        self.b.write_bytes(self.a.read_bytes())
        self.assertEqual(self.mask()['overlap_percent'],0)

    def test_relative_gate(self):
        hi=tone(level=-20,seconds=3)
        lo=tone(level=-52,seconds=5)
        self.a.write_bytes(riff(1,16,2,48000,hi[-3*48000*4:]+lo[-5*48000*4:]))
        m=self.meter()
        self.assertLess(m['gated_blocks'],m['blocks']//2)
        self.assertAlmostEqual(m['integrated_lufs'],-20,delta=.3)

    def test_level_matched_preview(self):
        self.a.write_bytes(tone(seconds=2))
        self.b.write_bytes(tone(rate=44100,level=-29,seconds=2))
        msg=dict(jsonrpc='2.0',id=1,method='tools/call',
                 params=dict(name='fl_compare_audio',arguments=dict(self.pair,listen_seconds=1.25)))
        out=subprocess.run([SERVER,'--offline'],input=json.dumps(msg)+'\n',text=True,stdout=subprocess.PIPE,
                           timeout=10,check=True)
        result=json.loads(out.stdout)['result']
        data=result['structuredContent']
        self.assertTrue(data['matched'])
        self.assertAlmostEqual(data['gain_a_db'],-6,delta=.02)
        self.assertEqual(data['gain_b_db'],0)
        self.assertEqual(data['switch_seconds'],1.25)
        self.assertAlmostEqual(data['matched_reference_minus_a_db'][5]['db'],0,delta=.03)
        raw=base64.b64decode(result['content'][1]['data'],validate=True)
        with wave.open(io.BytesIO(raw)) as wav:
            self.assertEqual(wav.getnframes(),60000)
            self.assertEqual(wav.getnchannels(),2)
            a,b=[wav.readframes(30000) for _ in range(2)]
        rms=lambda buf:math.sqrt(sum(x*x for x, in struct.iter_unpack('<h',buf))/(len(buf)//2))
        self.assertAlmostEqual(rms(a)/rms(b),1,delta=.002)
        call('fl_check_masking',self.pair,True)

    def test_masking_discriminates_low_notes(self):
        self.a.write_bytes(tone(hz=60,seconds=1.5))
        self.b.write_bytes(self.a.read_bytes())
        same=self.mask()
        self.assertAlmostEqual(same['overlap_percent'],100,places=2)
        self.assertAlmostEqual(same['hotspots'][0]['hz'],60,delta=3)
        self.b.write_bytes(tone(hz=142,seconds=1.5))
        separate=self.mask()
        self.assertLess(separate['overlap_percent'],1)
        self.assertGreater(separate['simultaneous_frames'],0)

    def test_inputs_and_range_guards(self):
        self.a.write_bytes(tone())
        self.b.write_bytes(tone())
        for opt in [dict(min_hz=90,max_hz=95),dict(start_seconds=2),dict(max_hz=450)]:
            call('fl_check_masking',dict(self.pair,**opt),True)
        for opt in [dict(start_bar=2),dict(start_seconds=0,bars=1,tempo_bpm=120),dict(seconds=0)]:
            call('fl_meter_audio',dict(self.single,**opt),True)
        for x in (float('nan'),float('inf')):
            self.a.write_bytes(riff(3,32,1,48000,struct.pack('<f',x)*5000))
            call('fl_meter_audio',self.single,True)


if __name__=='__main__':
    unittest.main()
