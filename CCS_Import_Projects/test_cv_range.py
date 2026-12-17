"""Offline CV/LSV range and recording checks. No physical serial port."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import ec_dashboard as ec

META={'RTIA_OPTIONS_OHM':'1000,2000,10000,100000','RTIA_CALIBRATED_OHM':'9800.0'}


class RangeTests(unittest.TestCase):
    def test_command(self):
        for technique in ('CV','LSV'):
            values=ec.parameter_defaults(technique)
            legacy=ec.build_start(technique,values)
            for r in ec.available_rtia(META):
                self.assertEqual(ec.build_start(technique,values,rtia=r,meta=META),
                                 legacy[:-1]+f',{r}\n'.encode())
            for r,meta in [(1000,{}),(3000,META),(1000.5,META)]:
                with self.assertRaises(ValueError):
                    ec.build_start(technique,values,rtia=r,meta=meta)

    def test_feedback_and_save(self):
        s=ec.Session('CV')
        s.meta.update(META)
        s.check_resistor=True
        s.feed('# CV_RUN_BEGIN')
        for i,v in enumerate(range(-50,51,5)):
            s.feed(f'CV,0,{i},{250*i},{v},{v/10+.1}')
        self.assertIn('10 kΩ',ec.cv_feedback(s)[0])
        s.feed('CV,0,21,5250,55,85')
        self.assertTrue(ec.cv_feedback(s)[1])
        self.assertNotIn('load',ec.cv_feedback(s)[0])
        s.feed('# CV_ADC_RAIL_SAMPLES,3')
        self.assertIn('3 ADC rail',ec.cv_feedback(s)[0])
        s.meta['RTIA_CALIBRATED_OHM']='1020'
        s.feed('# CV_RUN_BEGIN')
        s.feed('CV,0,0,0,0,85')
        self.assertFalse(ec.cv_feedback(s)[1])
        with tempfile.TemporaryDirectory() as folder:
            loaded=ec.load_session(ec.save_session(Path(folder)/'test.csv',s))
            self.assertEqual(loaded.cv_runs,s.cv_runs)
            self.assertEqual(loaded.cv_runs['1']['rails'],3)

    def test_grid(self):
        self.assertEqual(ec.sweep_grid('CV',-200,800,step_mv=10),(200,10))
        self.assertEqual(ec.sweep_grid('LSV',800,-200,step_mv=2.5),(400,2.5))
        self.assertEqual(ec.sweep_grid('CV',50,-50,points=40),(40,5))
        self.assertEqual(ec.sweep_grid('CV',0,100,step_mv=7),(28,100/14))
        for args in (dict(points=5),dict(step_mv=0),dict(step_mv=.01),dict(step_mv='nan')):
            with self.assertRaises(ValueError):
                ec.sweep_grid('CV',0,100,**args)

    def test_dashboard(self):
        import matplotlib.pyplot as plt
        from matplotlib.widgets import Button
        from unittest.mock import MagicMock
        link=MagicMock()
        link.in_waiting=512
        link.read.return_value=(b'# CV_META_SCHEMA,MSP430_CV_UART_V1\n'
                                b'# CV_META_RTIA_OPTIONS_OHM,1000,10000\n# CV_STATE,IDLE\n')
        with patch('serial.Serial',return_value=link),patch('serial.tools.list_ports.comports',return_value=[]),patch.object(plt,'show'):
            ec.main('CV',['--port','dummy'])
            fig=plt.gcf()
            anim,widgets=fig._ec_keepalive
            anim._func(0)
            buttons={w.label.get_text():w for w in widgets if isinstance(w,Button)}
            from matplotlib.widgets import TextBox
            boxes=[w for w in widgets if isinstance(w,TextBox)]
            start,vertex,points=boxes[:3]
            step=boxes[-1]
            self.assertEqual(step.text,'20')
            step.set_val('10')
            self.assertEqual(points.text,'200')
            vertex.set_val('300')
            self.assertEqual(points.text,'100')
            points.set_val('200')
            self.assertEqual(step.text,'5')
            vertex.set_val('800')
            self.assertEqual(step.text,'10')
            step.set_val('0')
            buttons['Start']._observers.process('clicked',None)
            self.assertEqual(points.text,'')
            step.set_val('7')
            self.assertEqual(points.text,'286')
            buttons['Start']._observers.process('clicked',None)
            link.write.assert_called_with(b'S,-200,800,286,50,10,1,0,500\n')
            anim._func(1)
            link.write.reset_mock()
            with patch.object(fig.canvas.manager,'window',None,create=True),patch.object(ec,'range_dialog',return_value=(1000,True)):
                buttons['10 kΩ  ▾']._observers.process('clicked',None)
            link.write.assert_not_called()
            self.assertEqual(step.text,'5')
            buttons['Start']._observers.process('clicked',None)
            link.write.assert_called_with(b'S,-50,50,40,10,10,1,0,500,1000\n')
            plt.close(fig)
