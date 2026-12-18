"""Amperometry and chronoamperometry range selection without a connected board."""
import csv
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock,patch
import zipfile
import ec_dashboard as ec
from test_chrono_protocol import function

ROOT=Path(__file__).resolve().parent
TECH={'AMP':'Handover_Amperometric','CA':'Handover_Chronoamperometric'}


class CurrentRanges(unittest.TestCase):
    def test_firmware_accepts_only_internal_ranges(self):
        for tech,folder in TECH.items():
            root=ROOT/folder
            main=(root/'main.c').read_text()
            source='''#include <assert.h>
#include "ec_rtia.h"
#include "ec_protocol.h"
void writeUIntUART(uint32_t x){}
void writeStringUART(const char *s){}
void writeFloatUART(float x){}
void writeNewLine(void){}
void writeChar(char ch){}
#define APPBUFF_SIZE 1
static uint32_t AppBuff[1],P2OUT;
#define BIT3 8
static unsigned calls;
static uint32_t chosen;
'''
            if tech=='CA':
                source+='''
#include "Chrono/ChronoAmperometric.h"
static AppCHRONOAMPCfg_Type cfg;
static uint32_t ca_platform_ready=1,ca_running,ca_duration_ms,ca_index,ca_count;
static int32_t ca_base_mv,ca_step_mv;
volatile uint8_t ec_stop;
void CAError(const char *s){}
void CAStop(const char *s){}
void CAState(void){}
void CAMetadata(void){}
void AD5940_Delay10us(uint32_t t){}
AD5940Err AppCHRONOAMPGetCfg(void *p){*(AppCHRONOAMPCfg_Type**)p=&cfg;return AD5940ERR_OK;}
AD5940Err AppCHRONOAMPCtrl(int32_t c,void*p){return AD5940ERR_OK;}
AD5940Err AppCHRONOAMPInit(uint32_t *p,uint32_t n){
    assert(cfg.ReDoRtiaCal && cfg.bParaChanged && cfg.RtiaCalValue.Magnitude==0);
    chosen=cfg.LptiaRtiaSel;calls++;return AD5940ERR_OK;
}
'''+function(main,'static void CAStart(')+'''
void start(int32_t *args,uint8_t argc,int busy){ca_running=busy;CAStart(args,argc);}
'''
            else:
                source+='''
#include "Amperometric/Amperometric.h"
#define AMP_RTIA_NOMINAL_OHM 10000u
#define AMP_SAMPLE_PERIOD_MS 100u
#define AMP_MIN_SAMPLE_PERIOD_MS 50u
#define AMP_MAX_SAMPLE_PERIOD_MS 10000u
static AppAMPCfg_Type cfg;
static int amp_platform_ready=1,amp_running,amp_start_requested;
static int32_t amp_potential_mv;
static uint32_t amp_requested_duration_ms,amp_requested_sample_period_ms,amp_requested_rtia;
static uint32_t amp_sample_index,amp_target_samples,amp_sample_period_ms,amp_run_number;
void AMPShowState(const char *s){}
void AMPShowMetadata(void){}
void AMPStopMeasurement(const char *s){}
uint32_t AD5940_ClrMCUIntFlag(void){return 1;}
AD5940Err AppAMPGetCfg(void *p){*(AppAMPCfg_Type**)p=&cfg;return AD5940ERR_OK;}
AD5940Err AppAMPCtrl(int32_t c,void*p){return AD5940ERR_OK;}
AD5940Err AppAMPInit(uint32_t *p,uint32_t n){
    assert(cfg.ReDoRtiaCal && cfg.bParaChanged && cfg.RtiaCalValue.Magnitude==0);
    chosen=cfg.LptiaRtiaSel;calls++;return AD5940ERR_OK;
}
'''+function(main,'static AD5940Err AMPStartMeasurement(')+'''
void start(int32_t *args,uint8_t argc,int busy){
    char command='S';amp_running=busy;amp_start_requested=0;
    '''+function(main,"if (command == 'S')")+'''
    if(amp_start_requested)AMPStartMeasurement(amp_requested_duration_ms,amp_requested_sample_period_ms);
}
'''
            command=ec.build_start(tech,ec.parameter_defaults(tech)).decode().strip()
            source+='''
int main(void){
    int32_t args[EC_MAX_ARGS];char command;uint8_t argc;
    assert(ec_parse_line("'''+command+'''",&command,&argc,args));
    assert(EC_RANGE_COUNT==19);
    for(unsigned i=0;i<EC_RANGE_COUNT;i++){
        args[argc]=ec_ranges[i].ohms;
        cfg.ReDoRtiaCal=bFALSE;cfg.bParaChanged=bFALSE;cfg.RtiaCalValue.Magnitude=123;
        start(args,argc+1,1);assert(calls==i);
        start(args,argc+1,0);assert(calls==i+1 && chosen==ec_ranges[i].selector);
    }
    args[argc]=12345;start(args,argc+1,0);assert(calls==19);
    start(args,argc,0);assert(calls==20 && chosen==LPTIARTIA_10K);
}
'''
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'test.c';p.write_text(source)
                subprocess.run(['cc','-std=c99','-I'+str(root),str(p),'-o',str(p.with_suffix(''))],check=True)
                subprocess.run([str(p.with_suffix(''))],check=True)

    def test_gui_to_export(self):
        import matplotlib.pyplot as plt
        from matplotlib.widgets import Button
        for tech in TECH:
            with self.subTest(tech=tech),tempfile.TemporaryDirectory() as d:
                link=MagicMock()
                link.in_waiting=1024
                link.read.return_value=(f'# {tech}_META_SCHEMA,{ec.SCHEMAS[tech]}\n'
                    f'# {tech}_META_RTIA_OPTIONS_OHM,1000,10000,20000\n# {tech}_STATE,IDLE\n').encode()
                auto=ec.AutoSave(tech,d)
                with patch('serial.Serial',return_value=link),patch('serial.tools.list_ports.comports',return_value=[]),patch.object(plt,'show'),patch.object(ec,'AutoSave',return_value=auto):
                    ec.main(tech,['--port','dummy'])
                    fig=plt.gcf()
                    anim,widgets=fig._ec_keepalive
                    anim._func(0)
                    buttons={w.label.get_text():w for w in widgets if isinstance(w,Button)}
                    with patch.object(ec,'range_dialog',return_value=(20000,False)):
                        buttons['10 kΩ  ▾']._observers.process('clicked',None)
                    link.write.assert_called_once_with(b'M\n')
                    buttons['Start']._observers.process('clicked',None)
                    legacy=ec.build_start(tech,ec.parameter_defaults(tech))
                    link.write.assert_called_with(legacy[:-1]+b',20000\n')
                    with self.assertRaises(ValueError):
                        ec.build_start(tech,ec.parameter_defaults(tech),rtia=20000,meta={})
                    meta=f'# {tech}_META_RTIA_NOMINAL_OHM,20000\n# {tech}_META_RTIA_CALIBRATED_OHM,20500\n'
                    begin=f'# {tech}_RUN_BEGIN\n'
                    link.read.return_value=((begin+meta if tech=='AMP' else meta+begin)+
                        f'# {tech}_STATE,RUNNING\n{tech},0,0,41\n# {tech}_RUN_END,COMPLETED,1\n# {tech}_STATE,IDLE\n').encode()
                    anim._func(1)
                    auto.finish()
                    saved=ec.load_session(auto.path)
                    self.assertFalse(saved.warnings)
                    self.assertTrue(ec.current_feedback(saved)[1])
                    out=Path(d)/'share.zip'
                    ec.export_bundle(out,saved,[1])
                    with zipfile.ZipFile(out) as z:
                        row=next(csv.DictReader(io.StringIO(z.read('runs.csv').decode())))
                        self.assertEqual(float(row['rtia_nominal_ohm']),20000)
                        self.assertEqual(float(row['rtia_calibrated_ohm']),20500)
                    plt.close(fig)
