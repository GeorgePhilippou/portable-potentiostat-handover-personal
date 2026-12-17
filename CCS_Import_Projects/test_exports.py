import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock,patch
import ec_dashboard as ec


class Exports(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)

    def test_all_techniques(self):
        for tech,sample in [('CV','CV,0,0,10,-40,-5.8'),('LSV','CV,0,0,10,-40,-5.8'),
                            ('CA','CA,0,0,15'),('AMP','AMP,0,0,14'),
                            ('OCP','OCP,0,0,0.111,33000'),('EIS','EIS,0,0,50,1000,6800,0,6800,0')]:
            with self.subTest(tech=tech):
                session=ec.Session(tech)
                prefix=sample.split(',')[0]
                for i in (1,2):
                    session.pending_parameters=ec.parameter_defaults(tech)
                    session.feed(f'# {prefix}_META_BUILD_ID,TEST{i}')
                    session.feed(f'# {prefix}_RUN_BEGIN')
                    if tech=='AMP':
                        session.feed(f'# AMP_META_POTENTIAL_MV,{100*i}')
                    session.feed(sample)
                    session.feed(f'# {prefix}_RUN_END,COMPLETED')
                session.notes=['PRIVATE']
                session.purpose='PRIVATE'
                session.plot_settings={'hidden_runs':[1],'average_samples':5}
                loaded=ec.load_session(ec.save_session(self.folder/(tech+'.csv'),session))
                self.assertEqual(len(loaded.records),2)
                self.assertEqual(loaded.run_info,session.run_info)
                if tech=='AMP':
                    self.assertEqual(loaded.run_info['1']['meta']['POTENTIAL_MV'],'100')
                path=self.folder/(tech+'.zip')
                ec.export_bundle(path,loaded,[2])
                with zipfile.ZipFile(path) as z:
                    self.assertIsNone(z.testzip())
                    self.assertNotIn('runs/run_001.csv',z.namelist())
                    self.assertEqual(z.read('runs/run_002.csv'),z.read('samples.csv'))
                    self.assertTrue(z.read('plot.png').startswith(b'\x89PNG'))
                    self.assertNotIn(b'PRIVATE',z.read('settings.json'))
                    self.assertEqual(json.loads(z.read('settings.json'))['2']['firmware']['BUILD_ID'],'TEST2')
                    rows=list(csv.DictReader(io.StringIO(z.read('samples.csv').decode())))
                    self.assertEqual([r['run'] for r in rows],['2'])
                with self.assertRaises(FileExistsError):
                    ec.export_bundle(path,loaded,[1,2])

    def test_recovery(self):
        session=ec.Session('CV')
        auto=ec.AutoSave('CV',self.folder)
        session.feed('# CV_RUN_BEGIN')
        session.feed('CV,0,0,10,0,0')
        auto.dirty=True
        auto.checkpoint(session,{})
        auto.pending.result()
        self.assertEqual(ec.load_session(auto.path).run_info['1']['end'],'INCOMPLETE')
        session.feed('# CV_RUN_END,USER_STOP')
        session.feed('# CV_RUN_BEGIN')
        session.feed('CV,0,0,10,1,2')
        session.feed('# CV_RUN_END,COMPLETED')
        auto.dirty=True
        auto.checkpoint(session,{},True)
        auto.finish()
        saved=ec.load_session(auto.path)
        self.assertEqual(len(saved.records),2)
        self.assertEqual(saved.run_info['1']['end'],'USER_STOP')
        self.assertEqual(saved.run_info['2']['end'],'COMPLETED')
        self.assertEqual(list(self.folder.iterdir()),[auto.path])

    def test_existing_cv(self):
        session=ec.Session('CV')
        for line in ['PC_COMMAND,S,-50,50,40,10,10,1,0,500,10000','# CV_META_RTIA_CALIBRATED_OHM,10870',
                     '# CV_RUN_BEGIN','# CV_RUN_END,COMPLETED']:
            session.events.append({'line':line})
        info=ec.legacy_runs(session)['1']
        self.assertEqual(info['parameters']['hold_ms'],500)
        self.assertEqual(info['meta']['RTIA_CALIBRATED_OHM'],'10870')

    def test_split_legacy_session(self):
        session=ec.Session('CV')
        session.pending_parameters={'steps':80}
        session.events=[{'line':line} for mode in (1,0) for line in
                        (f'# CV_META_ONE_DIR,{mode}.0000','# CV_RUN_BEGIN','# CV_RUN_END,COMPLETED')]
        session.run=1
        session.feed('CV,0,0,10,-190,-28')
        p=ec.save_session(self.folder/'split.csv',session)
        lines=p.read_text().splitlines()
        header=json.loads(lines[0][2:])
        header.pop('run_info')
        p.write_text('# '+json.dumps(header)+'\n'+'\n'.join(lines[1:]))
        loaded=ec.load_session(p)
        self.assertEqual(loaded.run,1)
        self.assertEqual(loaded.run_info['1']['meta']['ONE_DIR'],'0.0000')
        self.assertEqual(loaded.run_info['1']['parameters']['steps'],80)

    def test_button_and_tick(self):
        import matplotlib.pyplot as plt
        from matplotlib.backends.qt_compat import QtWidgets as qt
        auto=ec.AutoSave('OCP',self.folder)
        link=MagicMock()
        link.in_waiting=100
        link.read.return_value=b'# OCP_RUN_BEGIN\nOCP,0,10,0.1\n# OCP_RUN_END,COMPLETED,1\n# OCP_STATE,IDLE\n'
        with patch('serial.Serial',return_value=link),patch('serial.tools.list_ports.comports',return_value=[]),patch.object(plt,'show'),patch.object(ec,'AutoSave',return_value=auto):
            ec.main('OCP',['--port','test'])
            fig=plt.gcf()
            anim,widgets=fig._ec_keepalive
            buttons={w.label.get_text():w for w in widgets}
            anim._func(0)
            auto.pending.result()
            self.assertEqual(ec.load_session(auto.path).records[0]['voltage_V'],.1)
            buttons['Autosave on']._observers.process('clicked',None)
            self.assertFalse(auto.enabled)
            path=self.folder/'button.zip'
            with patch.object(qt.QInputDialog,'getItem',return_value=('Run 1',True)),patch.object(qt.QFileDialog,'getSaveFileName',return_value=(str(path),'')):
                buttons['Export data']._observers.process('clicked',None)
            self.assertTrue(zipfile.is_zipfile(path))
            auto.finish()
            plt.close(fig)
