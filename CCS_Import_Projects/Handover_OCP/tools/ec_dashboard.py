#!/usr/bin/env python3
"""Individual electrochemical experiments with a shared UART/session engine.

Run cv_experiment.py, lsv_experiment.py, amp_experiment.py,
chrono_experiment.py or ocp_experiment.py. No IMU acquisition is included.
All saved samples are retained, including startup/transient samples.
"""
from __future__ import annotations
import argparse
import csv
import io
import json
import math
import re
import time
from datetime import datetime
from pathlib import Path

SCHEMAS = {'CV':'MSP430_CV_UART_V1','LSV':'MSP430_CV_UART_V1',
           'AMP':'MSP430_AMP_UART_V4','CA':'MSP430_CA_UART_V1','OCP':'MSP430_OCP_UART_V1','EIS':'MSP430_EIS_UART_V2'}
BAUD = {'CV':9600,'LSV':9600,'AMP':9600,'OCP':9600,'CA':9600,'EIS':9600}
FIELDS = {
 'EIS':[('start_hz','Start frequency (Hz)',1000),('stop_hz','End frequency (Hz)',20000),
        ('points','Frequency points',16),('amplitude_mVpp','Excitation (mV p-p)',20),
        ('period_ms','Minimum point interval (ms)',1000),('repeats','Sweeps',1),('log_grid','Log grid (1=yes)',1)],
 'CV':[('start_mV','Start (mV)',-200),('peak_mV','Vertex (mV)',800),('steps','Total steps',100),
       ('scan_rate','Scan rate (mV/s)',50),('delay_ms','Sample delay (ms)',10),('cycles','Cycles',1),('hold_ms','Initial hold (ms)',500)],
 'LSV':[('start_mV','Start (mV)',-200),('peak_mV','End (mV)',800),('steps','Steps',100),
        ('scan_rate','Scan rate (mV/s)',50),('delay_ms','Sample delay (ms)',10),('cycles','Sweeps',1),('hold_ms','Initial hold (ms)',500)],
 'AMP':[('potential_mV','Potential (mV)',400),('duration_s','Duration (s; 0=continuous)',60),('rate_hz','Sampling frequency (Hz)',10)],
 'OCP':[('duration_s','Duration (s; 0=continuous)',60),('rate_hz','Sampling frequency (Hz)',10)],
 'CA':[('base_mV','Initial potential (mV)',0),('step_mV','Step potential (mV)',400),
       ('duration_s','Step duration (s)',1),('hold_ms','Initial hold (ms)',500)],
}
COLUMNS = ['technique','run','sweep','index','time_ms','potential_mV','current_uA','voltage_V','arrival_time_s','adc_code',
           'frequency_hz','zreal_ohm','zimag_ohm','magnitude_ohm','phase_deg']


def ocp_voltage_label(meta):
    """Keep internal ADC bench tests distinct from electrode OCP."""
    convention = meta.get('POTENTIAL_CONVENTION', 'E_WE_MINUS_E_RE')
    if convention == 'INTERNAL_REFERENCE_VOLTAGE':
        return 'Internal 1.1 V reference (V)'
    if convention == 'ADC_POSITIVE_MINUS_NEGATIVE':
        return 'ADC differential voltage (V)'
    if convention == 'ADC_NEGATIVE_MINUS_POSITIVE':
        return 'ADC negative − positive voltage (V)'
    return 'WE − RE potential (V)'


def finite(value):
    number=float(value)
    if not math.isfinite(number): raise ValueError('Parameters and samples must be finite numbers')
    return number


def integer(value):
    number=finite(value)
    if number != int(number): raise ValueError('This parameter requires a whole number')
    return int(number)


def bounded(value, low, high, label):
    number=integer(value)
    if not low <= number <= high: raise ValueError(f'{label} must be between {low} and {high}')
    return number


def duration_ms(value, low=0, high=2147483647):
    number=finite(value)*1000
    result=round(number)
    if not low <= result <= high or abs(number-result)>0.00001:
        raise ValueError('Duration must be within range and use whole milliseconds')
    return result


def sweep_grid(technique, start, vertex, *, points=None, step_mv=None):
    """One point per DAC update. The initial hold contributes no point."""
    span=abs(bounded(vertex,-800,800,'Vertex/end')-bounded(start,-800,800,'Start'))
    legs=2 if technique=='CV' else 1
    if not span:
        raise ValueError('Change start or end')
    if step_mv is not None:
        step=finite(step_mv)
        if step<=0 or step>span/(4//legs) or step<span*legs/2000:
            raise ValueError(f'Step {span*legs/2000:g}–{span*legs/4:g} mV')
        # Round intervals per leg so CV always returns to the start.
        count=legs*math.floor(span/step+.5)
    else:
        count=bounded(points,4,2000,'Points')
        if count%legs:
            raise ValueError('Use even CV points')
    return count,span*legs/count


def available_rtia(meta):
    try:
        return sorted({int(v) for v in meta.get('RTIA_OPTIONS_OHM','').split(',')
                       if 0 < int(v) <= 512000})
    except ValueError:
        return []


RANGE_BUILDS={'CV':'CV/LSV R4','LSV':'CV/LSV R4','AMP':'Amperometry R5','CA':'Chronoamperometry R4'}


def range_dialog(parent, options, selected, technique='CV'):
    from matplotlib.backends.qt_compat import QtWidgets as qt
    dialog=qt.QDialog(parent)
    dialog.setWindowTitle('Current range')
    layout=qt.QVBoxLayout(dialog)
    layout.addWidget(qt.QLabel('Internal feedback resistor (RTIA)'))
    combo=qt.QComboBox()
    for r in options:
        combo.addItem(f'{r/1000:g} kΩ    ·    approx. ±{900000/r:.3g} µA',r)
    combo.setCurrentIndex(max(0,combo.findData(selected or 10000)))
    combo.setEnabled(bool(options))
    layout.addWidget(combo)
    layout.addWidget(qt.QLabel(
        'Lower RTIA for larger currents. Higher RTIA for smaller signals.\n'
        'Estimates assume 0.9 V across RTIA. Actual headroom can differ.'
        if options else f'Fixed by firmware. Flash {RANGE_BUILDS[technique]} to select RTIA.'))
    preset=None
    if technique in {'CV','LSV'}:
        preset=qt.QCheckBox('Resistor check  ·  −50 to +50 mV at 10 mV/s')
        layout.addWidget(preset)
        layout.addWidget(qt.QLabel('40 steps, 10 ms delay, 500 ms hold, one sweep.\n'
                                   'This replaces the sweep fields. Press Start separately.'))
    else:
        layout.addWidget(qt.QLabel('Applies on the next Start. Check the peak current, including the initial transient.'))
    standard=getattr(qt.QDialogButtonBox,'StandardButton',qt.QDialogButtonBox)
    buttons=qt.QDialogButtonBox(standard.Ok | standard.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec()==getattr(qt.QDialog,'DialogCode',qt.QDialog).Accepted:
        return combo.currentData(),bool(preset and preset.isChecked())


def current_feedback(session):
    """Assess raw samples using only the calibration reported for this run."""
    info=session.run_info.get(str(session.run),{})
    data=session.cv_runs.get(str(session.run),info.get('meta',{}))
    rows=[r for r in session.records if r['run']==session.run]
    if not rows:
        return '',False
    peak=max(abs(r['current_uA']) for r in rows)
    label=f'Run {session.run}   ·   peak |I| {peak:.4g} µA'
    try:
        rtia=finite(data.get('RTIA_CALIBRATED_OHM',0))
    except ValueError:
        rtia=0
    if rtia>0:
        label+=f'   ·   calibrated RTIA {rtia/1000:.4g} kΩ'
    if info.get('range_mismatch') or data.get('mismatch'):
        return label+'   ·   RTIA mismatch. Check firmware.',True
    if data.get('rails'):
        return label+f"   ·   {data['rails']} ADC rail samples. Reduce RTIA or span.",True
    if rtia>0 and peak*rtia>=810000:
        return label+'   ·   Near range limit. Reduce RTIA.',True
    if data.get('resistor') and len(rows)>=10 and rtia>0:
        x=[r['potential_mV'] for r in rows]
        y=[r['current_uA'] for r in rows]
        mx,my=sum(x)/len(x),sum(y)/len(y)
        xx=sum((v-mx)**2 for v in x)
        yy=sum((i-my)**2 for i in y)
        xy=sum((v-mx)*(i-my) for v,i in zip(x,y))
        if max(x)-min(x)>=80 and xy>0 and xy*xy>=.995*xx*yy:
            label+=f'   ·   apparent load ≈ {xx/xy:.4g} kΩ'
        else:
            label+='   ·   No reliable linear fit yet'
    return label,False


cv_feedback=current_feedback  # Compatibility for scripts using the previous CV helper.


def build_start(technique, values, *, rtia=None, meta=None):
    if technique in {'CV','LSV'}:
        start=bounded(values['start_mV'],-800,800,'Start potential')
        peak=bounded(values['peak_mV'],-800,800,'End/vertex potential')
        steps=bounded(values['steps'],4,2000,'Steps')
        rate=bounded(values['scan_rate'],1,1000,'Scan rate')
        delay=bounded(values['delay_ms'],1,10000,'Sample delay')
        cycles=bounded(values['cycles'],1,100,'Cycles')
        hold=bounded(values['hold_ms'],0,60000,'Initial hold')
        one_dir=int(technique=='LSV')
        if start==peak: raise ValueError('Start and end/vertex potentials must differ')
        if technique=='CV' and steps%2: raise ValueError('CV requires an even total step count')
        period=abs(peak-start)*(1 if one_dir else 2)*1000/rate/steps
        if not 100 <= period <= 10000 or delay > period-2:
            raise ValueError('Choose a step period of 100–10000 ms, with sample delay at least 2 ms shorter')
        args=[start,peak,steps,rate,delay,cycles,one_dir,hold]
    elif technique in {'AMP','OCP'}:
        duration=duration_ms(values['duration_s'])
        rate=finite(values['rate_hz'])
        if not 0.1 <= rate <= 20: raise ValueError('Sampling frequency must be 0.1–20 Hz')
        period=round(1000/rate)
        args=[duration,period]
        if technique=='AMP': args.append(bounded(values['potential_mV'],-800,800,'Potential'))
    elif technique=='CA':
        base=bounded(values['base_mV'],-800,800,'Initial potential')
        step=bounded(values['step_mV'],-800,800,'Step potential')
        if base==step: raise ValueError('Chronoamperometry requires a potential step')
        args=[base,step,duration_ms(values['duration_s'],10,60000),bounded(values['hold_ms'],0,60000,'Initial hold')]
    elif technique=='EIS':
        start=int(round(finite(values['start_hz'])*1000))
        if not 100<=start<=200000000:raise ValueError('Start frequency must be 0.1–200000 Hz')
        stop=int(round(finite(values['stop_hz'])*1000))
        if not 100<=stop<=200000000:raise ValueError('End frequency must be 0.1–200000 Hz')
        if stop<=start:raise ValueError('End frequency must exceed start frequency')
        args=[start,stop,bounded(values['points'],2,100,'Frequency points'),
              bounded(values['amplitude_mVpp'],2,40,'Excitation mV p-p'),
              bounded(values['period_ms'],500,10000,'Point interval ms'),
              bounded(values['repeats'],1,10,'Sweeps'),bounded(values['log_grid'],0,1,'Log grid')]
    else: raise ValueError('Unknown technique')
    if rtia is not None:
        if technique not in RANGE_BUILDS or integer(rtia) not in available_rtia(meta or {}):
            raise ValueError('Range unavailable on this firmware. Reconnect and check RTIA.')
        args.append(integer(rtia))
    return ('S,'+','.join(map(str,args))+'\n').encode('ascii')


class Session:
    def __init__(self, technique):
        self.technique=technique
        self.meta={}
        self.records=[]
        self.events=[]
        self.notes=[]
        self.run_notes={}
        self.warnings=[]
        self.run_info={}
        self.purpose=''
        self.cv_runs={}
        self.check_resistor=False
        self.run=0
        self.state='UNKNOWN'
        self.last={}
        self.pending_parameters={}
        self.plot_settings={}
        self.started_at=None

    @property
    def compatible(self):
        return self.meta.get('SCHEMA') == SCHEMAS[self.technique]

    def feed(self,line,arrival=None):
        arrival=time.monotonic() if arrival is None else arrival
        prefix='CV' if self.technique in {'CV','LSV'} else self.technique
        if line.startswith('# '+prefix+'_META_'):
            key,value=line[len('# '+prefix+'_META_'):].split(',',1)
            self.meta[key]=value
            # Amperometry announces the run before sending its configuration.
            info=self.run_info.get(str(self.run))
            if prefix=='AMP' and info and info.get('end')=='INCOMPLETE':
                info['meta'][key]=value
            self.events.append({"arrival_time_s":arrival,"line":line})
            return
        if line.startswith('#'):
            self.events.append({'arrival_time_s':arrival,'line':line})
            if line.startswith('# '+prefix+'_STATE,'):
                self.state=line.split(',',1)[1]
            elif line.startswith('# '+prefix+'_RUN_BEGIN'):
                self.run+=1
                self.last={}
                self.started_at=arrival
                self.run_info[str(self.run)]={'parameters':dict(self.pending_parameters),
                    'meta':dict(self.meta),'end':'INCOMPLETE','warning_start':len(self.warnings),
                    'started_at':datetime.now().astimezone().isoformat()}
                if prefix=='AMP' and available_rtia(self.meta):
                    for key in ('RTIA_NOMINAL_OHM','RTIA_CALIBRATED_OHM'):
                        self.meta.pop(key,None)
                        self.run_info[str(self.run)]['meta'].pop(key,None)
                if prefix=='CV':
                    self.cv_runs[str(self.run)]={**self.meta,'resistor':self.check_resistor}
                    self.check_resistor=False
            elif line.startswith('# CV_ADC_RAIL_SAMPLES,'):
                count=integer(line.split(',')[1])
                self.cv_runs.setdefault(str(self.run),{})['rails']=count
                if count:
                    self.warnings.append(f'Run {self.run} hit ADC rails on {count} samples')
            elif line.startswith('# '+prefix+'_SWEEP_END,'):
                fields=line.split(',')
                if len(fields)==3:
                    sweep=int(fields[1]);expected=int(fields[2])
                    received=sum(r['run']==self.run and r['sweep']==sweep for r in self.records)
                    if received!=expected: self.warnings.append(f'Sweep {sweep+1}: device sent {expected}, PC retained {received}')
            elif line.startswith('# '+prefix+'_RUN_END,'):
                self.state='IDLE'
                fields=line.split(',');reason=fields[1]
                self.run_info.setdefault(str(self.run),{})['end']=reason
                if prefix!='CV' and len(fields)>=3:
                    expected=int(fields[2]);received=sum(r['run']==self.run for r in self.records)
                    if received!=expected: self.warnings.append(f'Run: device sent {expected}, PC retained {received}')
                if reason != 'COMPLETED' and reason != 'USER_STOP': self.warnings.append(reason)
                info=self.run_info[str(self.run)]
                if 'warning_start' in info:
                    info['warning_count']=len(self.warnings)-info.pop('warning_start')
            elif line.startswith('# '+prefix+'_ERROR,'): self.warnings.append(line)
            return
        if not line.startswith(prefix+','): return
        try:
            parts=line.split(',')
            adc_code=''
            impedance={}
            if prefix=='EIS':
                if len(parts)!=9:raise ValueError('Wrong EIS record length')
                sweep=integer(parts[1]);index=integer(parts[2]);stamp=finite(parts[3])
                impedance=dict(zip(['frequency_hz','zreal_ohm','zimag_ohm','magnitude_ohm','phase_deg'],map(finite,parts[4:])))
                if impedance['frequency_hz']<=0 or impedance['magnitude_ohm']<=0 or abs(impedance['phase_deg'])>180.001:
                    raise ValueError('Invalid frequency, magnitude or phase')
                if abs(math.hypot(impedance['zreal_ohm'],impedance['zimag_ohm'])-impedance['magnitude_ohm'])>max(.1,impedance['magnitude_ohm']*1e-5):
                    raise ValueError('Complex impedance and magnitude disagree')
                potential=current=voltage=''
            elif prefix=='CV':
                if len(parts)!=6: raise ValueError('Wrong CV record length')
                sweep=integer(parts[1]);index=integer(parts[2]);stamp=finite(parts[3])
                potential=finite(parts[4]);current=finite(parts[5]);voltage=''
            else:
                if len(parts) not in ({4,5} if prefix=='OCP' else {4}): raise ValueError('Wrong record length')
                sweep=0;index=integer(parts[1]);stamp=finite(parts[2]);number=finite(parts[3])
                potential='';current='';voltage=''
                if prefix=='OCP':
                    voltage=number
                    if len(parts)==5:
                        adc_code=bounded(parts[4],0,65535,'ADC code')
                else:
                    current=number
                    potential=finite(self.meta.get('STEP_MV' if prefix=='CA' else 'POTENTIAL_MV',0))
            if index<0 or stamp<0 or sweep<0: raise ValueError('Negative sample index/time')
        except (ValueError,IndexError,OverflowError) as exc:
            self.warnings.append(f'Malformed record: {line}: {exc}')
            return
        key=(self.run,sweep)
        previous=self.last.get(key)
        if previous is None and index!=0: self.warnings.append(f'Capture began at sample {index}')
        if previous is not None:
            if index != previous[0]+1: self.warnings.append(f'Sample sequence {previous[0]} → {index} in sweep {sweep+1}')
            if stamp <= previous[1]: self.warnings.append('Non-increasing device sample time')
        self.last[key]=(index,stamp)
        record={key:'' for key in COLUMNS}
        record.update(dict(zip(COLUMNS,[self.technique,self.run,sweep,index,stamp,potential,current,voltage,arrival,adc_code])))
        record.update(impedance)
        self.records.append(record)


def filename(directory,technique,purpose='experiment',date=None):
    date=date or datetime.now().strftime('%Y-%m-%d')
    purpose=re.sub(r'[^\w-]+','_',purpose.strip()).strip('_')[:56] or 'experiment'
    directory=Path(directory)
    for run in range(1,100000):
        path=directory/f'{date}_{technique}_{purpose}_Run{run:02d}.csv'
        if not path.exists() and not path.with_suffix('.png').exists(): return path
    raise ValueError('No unused session filename available')


def save_session(path, session):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    payload={'format':'EC_HANDOVER_SESSION_V1','technique':session.technique,'meta':session.meta,
             'run_info':session.run_info,'purpose':session.purpose,
             'cv_runs':session.cv_runs,'notes':session.notes,'run_notes':session.run_notes,'events':session.events,'warnings':session.warnings,
             'parameters':session.pending_parameters,'plot_settings':session.plot_settings,'saved_at':datetime.now().astimezone().isoformat()}
    # Exclusive creation protects an existing recording, even after a dialog selects it.
    with path.open('x',newline='',encoding='utf-8') as stream:
        stream.write('# '+json.dumps(payload,ensure_ascii=False)+'\n')
        writer=csv.DictWriter(stream,fieldnames=COLUMNS)
        writer.writeheader();writer.writerows(session.records)
    return path


class AutoSave:
    """One replaceable recovery file per session, with all disk writes off the GUI thread."""
    def __init__(self, technique, directory=None):
        from concurrent.futures import ThreadPoolExecutor
        import uuid
        self.directory=Path(directory or Path.home()/'Potentiostat Data'/'Autosave')
        stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        self.path=self.directory/f'{stamp}_{technique}_{uuid.uuid4().hex[:8]}.csv'
        self.worker=ThreadPoolExecutor(max_workers=1)
        self.pending=None
        self.enabled=True
        self.last=float('-inf')
        self.dirty=False

    def _write(self, snapshot):
        from tempfile import TemporaryDirectory
        self.directory.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=self.directory) as folder:
            temp=save_session(Path(folder)/'snapshot.csv',snapshot)
            temp.replace(self.path)
        return len(snapshot.records)

    def checkpoint(self, session, settings, force=False):
        import copy
        if not self.enabled or not self.dirty or not session.records:
            return
        if not force and (time.monotonic()-self.last<30 or
                          (self.pending and not self.pending.done())):
            return
        # Sample and event dictionaries are append-only. Freeze their lists
        # and copy mutable metadata before the serial receiver resumes.
        snapshot=copy.deepcopy(session,{id(session.records):session.records.copy(),
                                        id(session.events):session.events.copy()})
        snapshot.plot_settings=copy.deepcopy(settings)
        self.pending=self.worker.submit(self._write,snapshot)
        self.last=time.monotonic()
        self.dirty=False

    def poll(self):
        if self.pending and self.pending.done():
            pending,self.pending=self.pending,None
            try:
                return pending.result()
            except Exception:
                self.dirty=True
                raise

    def finish(self):
        self.worker.shutdown(wait=True)
        return self.poll()


def export_plot(technique, groups):
    """Plot only the exported raw data, without window controls or port names."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig=Figure(figsize=(9,5),layout='constrained')
    FigureCanvasAgg(fig)
    ax=fig.subplots()
    ax.set_title(NAMES[technique],loc='left',pad=14,weight='bold')
    x,y='time_ms','current_uA'
    xlabel,ylabel='Time (s)','Current (µA)'
    if technique in {'CV','LSV'}:
        x,xlabel='potential_mV','Commanded WE − RE potential (mV)'
    elif technique=='OCP':
        y,ylabel='voltage_V','Voltage (V)'
    elif technique=='EIS':
        x,y='zreal_ohm','zimag_ohm'
        xlabel,ylabel='Z′ (Ω)','−Z″ (Ω)'
    for run,rows in groups.items():
        for sweep in sorted({row['sweep'] for row in rows}):
            trace=[r for r in rows if r['sweep']==sweep]
            ax.plot([r[x]/1000 if x=='time_ms' else r[x] for r in trace],
                    [-r[y] if technique=='EIS' else r[y] for r in trace],
                    marker='.' if len(trace)<100 else None,linewidth=1.3,
                    label=f'Run {run} · sweep {sweep+1}')
    ax.set(xlabel=xlabel,ylabel=ylabel)
    if technique=='EIS':
        ax.set_aspect('equal',adjustable='datalim')
    ax.grid(alpha=.2)
    if len(ax.lines)<=10:
        ax.legend(fontsize=8)
    buf=io.BytesIO()
    fig.savefig(buf,format='png',dpi=180)
    return buf.getvalue()


def notes_text(session, runs, include_session=False, include_runs=False):
    """Render only notes explicitly selected for sharing, in original run order."""
    sections=[]
    def section(title, entries):
        if entries:
            body='\n\n'.join(f'{n}. {text}' for n,text in enumerate(entries,1))
            sections.append(f'{title}\n{body}')
    if include_session:
        section('Session notes',session.notes)
    if include_runs:
        for run in sorted(set(runs)):
            section(f'Run {run}',session.run_notes.get(str(run),[]))
    return '\n\n'.join(sections)


def note_dialog(parent, session):
    from matplotlib.backends.qt_compat import QtWidgets as qt
    from collections import Counter
    dialog=qt.QDialog(parent)
    dialog.setWindowTitle('Session and run notes')
    dialog.resize(500,400)
    layout=qt.QVBoxLayout(dialog)
    layout.addWidget(qt.QLabel('Attach note to'))
    target=qt.QComboBox()
    target.addItem('Whole session',None)
    counts=Counter(r['run'] for r in session.records)
    runs=set(counts).union(int(k) for k in session.run_info)
    for run in sorted(runs,reverse=True):
        info=session.run_info.get(str(run),{})
        description=f'Run {run}  ·  {counts[run]} samples'
        rtia=info.get('meta',{}).get('RTIA_NOMINAL_OHM')
        if rtia:
            description+=f'  ·  RTIA {rtia} Ω'
        target.addItem(description,run)
    layout.addWidget(target)
    history=qt.QPlainTextEdit()
    history.setReadOnly(True)
    history.setPlaceholderText('No notes for this selection yet.')
    layout.addWidget(history)
    layout.addWidget(qt.QLabel('New note'))
    entry=qt.QPlainTextEdit()
    entry.setPlaceholderText('Record an observation, sample ID or change to the setup.')
    layout.addWidget(entry)
    standard=getattr(qt.QDialogButtonBox,'StandardButton',qt.QDialogButtonBox)
    buttons=qt.QDialogButtonBox(standard.Ok | standard.Cancel)
    submit=buttons.button(standard.Ok)
    submit.setText('Add note')
    submit.setEnabled(False)
    entry.textChanged.connect(lambda:submit.setEnabled(bool(entry.toPlainText().strip())))
    def show_history():
        run=target.currentData()
        history.setPlainText(notes_text(session,[] if run is None else [run],run is None,run is not None))
    target.currentIndexChanged.connect(show_history)
    target.setCurrentIndex(1 if runs else 0)
    show_history()
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    entry.setFocus()
    if dialog.exec()==getattr(qt.QDialog,'DialogCode',qt.QDialog).Accepted:
        return target.currentData(),entry.toPlainText().strip()


def export_dialog(parent, session, choices):
    from matplotlib.backends.qt_compat import QtWidgets as qt
    dialog=qt.QDialog(parent)
    dialog.setWindowTitle('Export data')
    dialog.resize(490,360)
    layout=qt.QVBoxLayout(dialog)
    layout.addWidget(qt.QLabel('Include raw data, settings and plot for'))
    scope=qt.QComboBox()
    scope.addItems(list(choices))
    layout.addWidget(scope)
    whole=qt.QCheckBox('Include session notes (may describe other runs)')
    whole.setEnabled(bool(session.notes))
    per_run=qt.QCheckBox('Include notes for selected runs')
    layout.addWidget(whole)
    layout.addWidget(per_run)
    layout.addWidget(qt.QLabel('Notes preview'))
    preview=qt.QPlainTextEdit()
    preview.setReadOnly(True)
    preview.setPlaceholderText('No notes will be shared.')
    layout.addWidget(preview)
    def refresh():
        runs=choices[scope.currentText()]
        per_run.setEnabled(any(session.run_notes.get(str(r)) for r in runs))
        if not per_run.isEnabled():
            per_run.setChecked(False)
        preview.setPlainText(notes_text(session,runs,whole.isChecked(),per_run.isChecked()))
    scope.currentIndexChanged.connect(refresh)
    whole.toggled.connect(refresh)
    per_run.toggled.connect(refresh)
    refresh()
    standard=getattr(qt.QDialogButtonBox,'StandardButton',qt.QDialogButtonBox)
    buttons=qt.QDialogButtonBox(standard.Ok | standard.Cancel)
    buttons.button(standard.Ok).setText('Choose ZIP file…')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec()==getattr(qt.QDialog,'DialogCode',qt.QDialog).Accepted:
        return choices[scope.currentText()],whole.isChecked(),per_run.isChecked()


def export_bundle(path, session, runs, *, include_session_notes=False, include_run_notes=False):
    import zipfile
    from collections import defaultdict
    groups=defaultdict(list)
    selected=set(runs)
    for row in session.records:
        if row['run'] in selected:
            groups[row['run']].append(row)
    if not groups:
        raise ValueError('No samples selected for export')
    path=Path(path)
    if path.exists():
        raise FileExistsError(path)
    def table(rows, fields):
        stream=io.StringIO(newline='')
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
        return stream.getvalue()
    fields=[key for key in COLUMNS if key!='arrival_time_s' and
            any(r.get(key,'')!='' for rows in groups.values() for r in rows)]
    summary=[]
    metadata={}
    for run,rows in groups.items():
        key=str(run)
        info=session.run_info.get(key,{})
        meta=info.get('meta',session.cv_runs.get(key,{}))
        parameters=info.get('parameters',{})
        metadata[key]={'firmware':meta,'parameters':parameters,
                       'started_at':info.get('started_at'),'end':info.get('end','UNKNOWN')}
        status=info.get('end','UNKNOWN')
        if not re.fullmatch('[A-Z0-9_]+',status):
            status='UNKNOWN'
        entry=dict(run=run,technique=session.technique,samples=len(rows),
                   sweeps=len({r['sweep'] for r in rows}),end_status=status,
                   warning_count=info.get('warning_count',''),
                   adc_rail_samples=session.cv_runs.get(key,{}).get('rails',''))
        for field,_,_ in FIELDS[session.technique]:
            if field in parameters:
                entry[field]=finite(parameters[field])
        if session.technique in RANGE_BUILDS:
            for field in ('RTIA_NOMINAL_OHM','RTIA_CALIBRATED_OHM'):
                if field in meta:
                    entry[field.lower()]=finite(meta[field])
        if session.technique in {'CV','LSV'}:
            if {'start_mV','peak_mV','steps'}<=entry.keys() and entry['steps']:
                entry['step_mV']=abs(entry['peak_mV']-entry['start_mV'])*(2 if session.technique=='CV' else 1)/entry['steps']
        for field in ('current_uA','voltage_V','frequency_hz'):
            if field in fields:
                values=[r[field] for r in rows if r[field]!='']
                if values:
                    entry['min_'+field]=min(values)
                    entry['max_'+field]=max(values)
        summary.append(entry)
    guide="""Open samples.csv in Excel, Python or MATLAB. runs.csv summarises the selected runs.
Each run also has a separate CSV in the runs folder. plot.png shows the selected raw traces.
run and sweep are the original identifiers. Sweep and sample indices start at zero.
time_ms is device time within a sweep. Group by run and sweep before analysing time.
potential_mV is the commanded potential. OCP voltage_V is the measured channel.
EIS uses signed zimag_ohm in the CSV and its negative on the Nyquist plot.
settings.json contains per-run settings and firmware metadata where available.
UNKNOWN means no recorded end status. INCOMPLETE means no end message was received yet.
Check interrupted runs and sample counts before analysis. Blank values mean unavailable.
Session purpose, imported overlays and dashboard controls are excluded.
"""
    shared=notes_text(session,groups,include_session_notes,include_run_notes)
    guide+=('See notes.txt for the notes selected for sharing.\n' if shared else 'No notes were shared.\n')
    # Build before creating the final file. Never replace another export.
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('README.txt',guide)
        if shared:
            archive.writestr('notes.txt',shared+'\n')
        archive.writestr('runs.csv',table(summary,list(dict.fromkeys(k for row in summary for k in row))))
        archive.writestr('samples.csv',table((r for rows in groups.values() for r in rows),fields))
        for run,rows in groups.items():
            archive.writestr(f'runs/run_{run:03d}.csv',table(rows,fields))
        archive.writestr('settings.json',json.dumps(metadata,indent=2,ensure_ascii=False))
        archive.writestr('plot.png',export_plot(session.technique,groups))
    with Path(path).open('xb') as stream:
        stream.write(buf.getbuffer())


def legacy_runs(session):
    """Recover settings only where recorded commands and run markers exist."""
    runs={}
    meta={}
    params={}
    run=0
    prefix='CV' if session.technique in {'CV','LSV'} else session.technique
    for event in session.events:
        line=event.get('line','')
        if line.startswith('PC_COMMAND,S,'):
            params={}
            try:
                a=[int(v) for v in line.split(',')[2:]]
                if prefix=='CV':
                    values=a[:6]+[a[7]]
                elif prefix in ('OCP','AMP'):
                    values=[a[0]/1000,1000/a[1]]
                    if prefix=='AMP':
                        values.insert(0,a[2])
                elif prefix=='CA':
                    values=[a[0],a[1],a[2]/1000,a[3]]
                elif prefix=='EIS':
                    values=[a[0]/1000,a[1]/1000]+a[2:]
                params=dict(zip((f[0] for f in FIELDS[session.technique]),values))
            except (ValueError,IndexError,ZeroDivisionError,OverflowError):
                params={}
        elif line.startswith('# '+prefix+'_META_') and ',' in line:
            k,v=line[len('# '+prefix+'_META_'):].split(',',1)
            meta[k]=v
            if prefix=='AMP' and run and runs[str(run)]['end']=='UNKNOWN':
                runs[str(run)]['meta'][k]=v
        elif line.startswith('# '+prefix+'_RUN_BEGIN'):
            run+=1
            runs[str(run)]={'parameters':params,'meta':dict(meta),'end':'UNKNOWN'}
            params={}
        elif line.startswith('# '+prefix+'_RUN_END,') and run:
            runs[str(run)]['end']=line.split(',')[1]
    return runs


def load_session(path, expected=None):
    with Path(path).open(encoding='utf-8-sig',newline='') as stream:
        first=stream.readline()
        if not first.startswith('# '): raise ValueError('This is not a handover session CSV')
        payload=json.loads(first[2:])
        if payload.get('format')!='EC_HANDOVER_SESSION_V1': raise ValueError('Unsupported session format')
        technique=payload['technique']
        if expected and technique!=expected: raise ValueError(f'This recording is {technique}, not {expected}')
        result=Session(technique)
        result.run_info=payload.get('run_info',{})
        result.purpose=payload.get('purpose','')
        result.run_notes=payload.get('run_notes',{})
        result.cv_runs=payload.get('cv_runs',{})
        result.meta=payload['meta'];result.notes=payload['notes'];result.events=payload['events']
        result.warnings=payload['warnings'];result.pending_parameters=payload.get('parameters',{})
        result.plot_settings=payload.get('plot_settings',{})
        for row in csv.DictReader(stream):
            if None in row or any(value is None for value in row.values()):
                raise ValueError('Session CSV row does not match its header; the recording may be incomplete')
            for key in COLUMNS[1:]:
                row.setdefault(key, '')
                if row[key]!='': row[key]=integer(row[key]) if key in {'run','sweep','index','adc_code'} else finite(row[key])
            result.records.append(row)
        recorded={str(row['run']) for row in result.records}
        if 'run_info' not in payload:
            recovered=legacy_runs(result)
            if len(recorded)==1:
                key=next(iter(recorded))
                # Older split files sometimes kept the complete CV + LSV event
                # log but renumbered a single retained run. Prefer file settings.
                candidates=list(recovered.values())
                if technique in {'CV','LSV'}:
                    candidates=[r for r in candidates if r['meta'].get('ONE_DIR','').split('.')[0]
                                in ('',str(int(technique=='LSV')))]
                info=candidates[0] if len(candidates)==1 else {}
                info['parameters']=info.get('parameters') or result.pending_parameters.copy()
                info['meta']=result.cv_runs.get(key) or info.get('meta') or result.meta.copy()
                result.run_info[key]=info
            elif recorded.issubset(recovered):
                result.run_info=recovered
        result.run=max((int(k) for k in recorded.union(result.run_info)),default=0)
        result.state='REVIEW'
        return result


def load_reference(path, technique):
    """Load a saved session or CSV with explicit units; never infer ambiguous units."""
    if technique=='EIS':return load_session(path,'EIS').records
    text=Path(path).read_text(encoding='utf-8-sig')
    if text.startswith('# '):
        try:
            other=load_session(path,technique)
            return other.records
        except (ValueError,KeyError,json.JSONDecodeError): pass
    lines=[s for s in text.splitlines() if s.strip() and not s.startswith('#')]
    reader=csv.reader(lines,delimiter=';' if any(';' in s for s in lines[:5]) else ',')
    rows=list(reader)
    aliases={
        'potential_mV':{'potential_mv','e / mv','potential (mv)','ewe/mv'},
        'potential_V':{'potential_v','e / v','potential (v)','ewe/v'},
        'current_uA':{'current_ua','i / ua','current (ua)','i/ua'},
        'current_A':{'current_a','i / a','current (a)','i/a'},
        'time_s':{'time_s','time (s)','time / s','t/s'},
        'time_ms':{'time_ms','time (ms)','time / ms','t/ms'},
        'voltage_V':{'voltage_v','voltage (v)','ocp_v'},
    }
    for h, row in enumerate(rows):
        normalized=[cell.lower().strip().replace('µ','u').replace('μ','u') for cell in row]
        mapping={key:normalized.index(value) for key,values in aliases.items() for value in values if value in normalized}
        xkeys={'potential_mV','potential_V'} if technique in {'CV','LSV'} else {'time_ms','time_s'}
        ykeys={'voltage_V','potential_V'} if technique=='OCP' else {'current_uA','current_A'}
        if not (xkeys & mapping.keys() and ykeys & mapping.keys()): continue
        result=[]
        for data in rows[h+1:]:
            if not data or all(not c.strip() for c in data): continue
            record={key:'' for key in COLUMNS}
            try:
                for key,index in mapping.items(): record[key]=finite(data[index])
                if 'potential_V' in mapping: record['potential_mV']=record['potential_V']*1000
                if 'current_A' in mapping: record['current_uA']=record['current_A']*1e6
                if 'time_s' in mapping: record['time_ms']=record['time_s']*1000
                if technique=='OCP' and 'voltage_V' not in mapping: record['voltage_V']=record['potential_V']
            except (ValueError,IndexError) as exc: raise ValueError('Reference CSV contains an invalid data row') from exc
            result.append(record)
        if not result: raise ValueError('Reference CSV has no data')
        return result
    raise ValueError('Reference CSV needs labelled columns with explicit potential/current/time units')


def parameter_defaults(technique, overrides=None):
    """Apply script settings without changing defaults for another experiment."""
    values = {key: default for key, _, default in FIELDS[technique]}
    if overrides:
        unknown = set(overrides) - set(values)
        if unknown:
            raise ValueError('Unknown experiment setting(s): ' + ', '.join(sorted(unknown)))
        values.update(overrides)
    build_start(technique, values)  # Validate before opening the device/window.
    return values


PALETTE = ['#00897b', '#e67e22', '#7356bf', '#2474bd', '#c04680']
ACCENTS = dict(zip(['OCP','CA','AMP','CV','LSV'], PALETTE));ACCENTS['EIS']='#067f91'
NAMES = {'OCP':'Open-circuit potential', 'CA':'Chronoamperometry',
         'AMP':'Amperometry', 'CV':'Cyclic voltammetry', 'LSV':'Linear sweep voltammetry','EIS':'Electrochemical impedance spectroscopy'}


def display_values(rows, key, window=1):
    """Trailing average for display only, restarting at each run/sweep boundary."""
    from collections import deque
    window=bounded(window,1,1000,'Display average samples')
    queue=deque();total=0.0;previous=None;result=[]
    for row in rows:
        group=(row.get('run'),row.get('sweep'))
        if group!=previous:queue.clear();total=0.0;previous=group
        value=finite(row[key]);queue.append(value);total+=value
        if len(queue)>window:total-=queue.popleft()
        result.append(total/len(queue))
    return result


def zero_limits(values, minimum_span):
    """A broad, zero-inclusive range rounded outward to readable boundaries."""
    values=[finite(v) for v in values]
    low=min([0.0]+values);high=max([0.0]+values)
    span=max(high-low,minimum_span)
    step=10**math.floor(math.log10(span))/2
    if low<0 and high>0:
        return math.floor((low-span*.05)/step)*step,math.ceil((high+span*.05)/step)*step
    if low<0:return -math.ceil(max(-low*1.1,minimum_span)/step)*step,0.0
    return 0.0,math.ceil(max(high*1.1,minimum_span)/step)*step


def validate_plot_settings(values, technique):
    result=dict(values)
    for axis in ('x','y'):
        if result[axis+'_mode'] not in ('Auto','Fixed','Latest window','From zero','Include zero'):
            raise ValueError('Unknown axis mode')
        if axis == 'y' and result[axis+'_mode'] == 'Latest window':
            raise ValueError('Latest window applies only to time')
        if result[axis+'_mode']=='Fixed':
            low=finite(result[axis+'_min']);high=finite(result[axis+'_max'])
            if low>=high: raise ValueError(f'{axis.upper()} minimum must be smaller than maximum')
            result[axis+'_min']=low;result[axis+'_max']=high
    if result['x_mode']=='Include zero' or result['y_mode']=='From zero':raise ValueError('Use From zero for time and Include zero for Y')
    if result['x_mode']=='From zero' and technique in {'CV','LSV'}:raise ValueError('From zero is for time plots; potential can be negative')
    result['hidden_runs']=[bounded(v,0,2147483647,'Run number') for v in result.get('hidden_runs',[])]
    result['hidden_overlays']=[bounded(v,0,2147483647,'Overlay number') for v in result.get('hidden_overlays',[])]
    result['average_samples']=bounded(result.get('average_samples',1),1,1000,'Display average samples')
    if technique=='EIS' and result['average_samples']!=1:raise ValueError('EIS plots retain individual frequency points; averaging across frequencies is disabled')
    if result['x_mode']=='Latest window':
        if technique in {'CV','LSV','EIS'}: raise ValueError('Latest window is for time plots; use Fixed for potential')
        result['window_s']=finite(result['window_s'])
        if result['window_s']<=0: raise ValueError('Time window must be positive')
    if result['style'] not in ('Line','Line + points','Points'): raise ValueError('Unknown trace style')
    return result


def apply_plot_limits(ax, settings, latest_time=None, *, duration_s=0, minimum_y_span=.5):
    if settings['x_mode']=='Fixed': ax.set_xlim(settings['x_min'], settings['x_max'])
    elif settings['x_mode']=='Latest window' and latest_time is not None:
        end=max(settings['window_s'],latest_time)
        ax.set_xlim(end-settings['window_s'],end)
    elif settings['x_mode']=='From zero':ax.set_xlim(0,max(1.0,finite(duration_s),latest_time or 0))
    if settings['y_mode']=='Fixed': ax.set_ylim(settings['y_min'], settings['y_max'])
    elif settings['y_mode']=='Include zero':
        values=[float(v) for line in ax.lines for v in line.get_ydata()]
        ax.set_ylim(*zero_limits(values,minimum_y_span))


def recorded_frequency(meta, technique):
    """Rate of retained measurements, distinct from the internal ADC clock."""
    try:
        if technique == 'CA':value=finite(meta['SAMPLE_RATE_HZ'])
        elif technique in {'OCP','AMP'}:value=1000/finite(meta['SAMPLE_PERIOD_MS'])
        else:value=1000*finite(meta['STEPS'])/finite(meta['DURATION_MS'])
        return value if value>0 else None
    except (KeyError,ValueError,ZeroDivisionError):return None


def run_visibility_dialog(parent, runs, overlay_names, hidden_runs, hidden_overlays):
    """Choose traces shown on screen; never remove acquired or saved samples."""
    from matplotlib.backends.qt_compat import QtWidgets
    dialog=QtWidgets.QDialog(parent);dialog.setWindowTitle('Manage plotted runs');dialog.resize(450,360)
    layout=QtWidgets.QVBoxLayout(dialog)
    hint=QtWidgets.QLabel('Uncheck a run to remove it from the plot.\nAll raw samples remain available for saving.');layout.addWidget(hint)
    scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True);body=QtWidgets.QWidget();rows=QtWidgets.QVBoxLayout(body)
    choices=[]
    for run,count in runs:
        box=QtWidgets.QCheckBox(f'Run {run} · {count} samples');box.setChecked(run not in hidden_runs);rows.addWidget(box);choices.append(('run',run,box))
    for index,name in enumerate(overlay_names):
        box=QtWidgets.QCheckBox('Overlay · '+name);box.setChecked(index not in hidden_overlays);rows.addWidget(box);choices.append(('overlay',index,box))
    rows.addStretch();scroll.setWidget(body);layout.addWidget(scroll)
    tools=QtWidgets.QHBoxLayout()
    for label,checked in [('Show all',True),('Clear plot',False)]:
        button=QtWidgets.QPushButton(label);button.clicked.connect(lambda _,value=checked:[box.setChecked(value) for _,_,box in choices]);tools.addWidget(button)
    layout.addLayout(tools)
    standard=getattr(QtWidgets.QDialogButtonBox,'StandardButton',QtWidgets.QDialogButtonBox)
    buttons=QtWidgets.QDialogButtonBox(standard.Ok | standard.Cancel);layout.addWidget(buttons)
    buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
    accepted=getattr(QtWidgets.QDialog,'DialogCode',QtWidgets.QDialog).Accepted
    if dialog.exec()!=accepted:return None
    return ([key for kind,key,box in choices if kind=='run' and not box.isChecked()],
            [key for kind,key,box in choices if kind=='overlay' and not box.isChecked()])


def plot_settings_dialog(parent, technique, settings):
    from matplotlib.backends.qt_compat import QtWidgets
    settings={'average_samples':1,'show_raw':False,**settings}
    dialog=QtWidgets.QDialog(parent);dialog.setWindowTitle('Plot settings — '+NAMES[technique])
    form=QtWidgets.QFormLayout(dialog)
    x_mode=QtWidgets.QComboBox();x_mode.addItems(['Auto','Fixed']+(['From zero'] if technique=='EIS' else [] if technique in {'CV','LSV'} else ['From zero','Latest window']))
    x_mode.setCurrentText(settings['x_mode']);form.addRow('X axis',x_mode)
    y_mode=QtWidgets.QComboBox();y_mode.addItems(['Include zero','Auto','Fixed']);y_mode.setCurrentText(settings['y_mode']);form.addRow('Y axis',y_mode)
    boxes={}
    xunit='Ω' if technique=='EIS' else 'V' if technique in {'CV','LSV'} else 's';yunit='Ω' if technique=='EIS' else 'V' if technique=='OCP' else 'µA'
    for key,label in [('x_min','X minimum ('+xunit+')'),('x_max','X maximum ('+xunit+')'),
                      ('y_min','Y minimum ('+yunit+')'),('y_max','Y maximum ('+yunit+')'),
                      ('window_s','Latest time window (s)'),('average_samples','Display average (samples; 1 = raw)')]:
        box=QtWidgets.QLineEdit(str(settings[key]));boxes[key]=box;form.addRow(label,box)
    if technique=='EIS':boxes['average_samples'].setEnabled(False)
    style=QtWidgets.QComboBox();style.addItems(['Line','Line + points','Points']);style.setCurrentText(settings['style']);form.addRow('Trace',style)
    grid=QtWidgets.QCheckBox('Show grid');grid.setChecked(settings['grid']);form.addRow(grid)
    legend=QtWidgets.QCheckBox('Show legend');legend.setChecked(settings['legend']);form.addRow(legend)
    raw=QtWidgets.QCheckBox('Show raw trace behind averaged trace');raw.setChecked(settings.get('show_raw',False));form.addRow(raw)
    hint=QtWidgets.QLabel('Averaging affects the displayed curve, including transients.\nDisplay settings only. All raw samples remain in the saved CSV.\nFor CV/LSV these limits apply to the potential plot; for EIS, Nyquist.')
    form.addRow(hint)
    standard=getattr(QtWidgets.QDialogButtonBox,'StandardButton',QtWidgets.QDialogButtonBox)
    buttons=QtWidgets.QDialogButtonBox(standard.Ok | standard.Cancel)
    form.addRow(buttons);result={}
    def apply():
        values={**settings,**{k:b.text() for k,b in boxes.items()},'x_mode':x_mode.currentText(),
                'y_mode':y_mode.currentText(),'style':style.currentText(),'grid':grid.isChecked(),'legend':legend.isChecked(),'show_raw':raw.isChecked()}
        try: result.update(validate_plot_settings(values,technique))
        except ValueError as exc: QtWidgets.QMessageBox.warning(dialog,'Check plot settings',str(exc));return
        dialog.accept()
    buttons.accepted.connect(apply);buttons.rejected.connect(dialog.reject)
    execute=getattr(dialog,'exec',None) or dialog.exec_
    return result if execute() else None


def main(technique, argv=None, *, default_port=None, default_baud=None,
         default_parameters=None, offline=False, auto_connect=True, minimum_voltage_span=0.002):
    parser=argparse.ArgumentParser(description=f'{technique} portable potentiostat experiment')
    parser.add_argument('--port', default=default_port);parser.add_argument('--baud',type=int,default=default_baud or BAUD[technique])
    parser.add_argument('--offline',action='store_true',default=offline);parser.add_argument('--session')
    parser.add_argument('--list-ports',action='store_true')
    args=parser.parse_args(argv)
    import serial
    import serial.tools.list_ports
    ports=list(serial.tools.list_ports.comports())
    if args.list_ports:
        for port in ports: print(f'{port.device}: {port.description}')
        return
    print('Available serial ports:')
    for port in ports:
        print(f'  {port.device}: {port.description}')
    print(f'Configured {technique} connection: {args.port or "automatic"} at {args.baud} baud')
    settings = parameter_defaults(technique, default_parameters)
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation
    from matplotlib.widgets import Button,TextBox
    session=load_session(args.session,technique) if args.session else Session(technique)
    if args.session and session.pending_parameters:
        settings=parameter_defaults(technique,{**settings,**session.pending_parameters})
    connection=None;buffer=b'';overlays=[];status='Offline';changed=True;connect_time=0.0
    awaiting_start=False;last_save_directory=Path.cwd()
    received_bytes=0;raw_lines=0;metadata_timeout_reported=False
    accent=ACCENTS[technique]
    fig=plt.figure(figsize=(12.8,8), facecolor='#eef3f8')
    fig.canvas.manager.set_window_title(f'{technique} portable potentiostat')
    fig.text(.075,.945,NAMES[technique],fontsize=18,weight='bold',color='#172b4d')
    subtitle=fig.text(.075,.913,'Portable potentiostat · live acquisition · raw samples retained',fontsize=9,color='#526174')
    from matplotlib.patches import Rectangle
    fig.patches.append(Rectangle((0,.975),1,.025,transform=fig.transFigure,facecolor=accent,edgecolor='none'))
    fig.patches.append(Rectangle((.705,.085),.275,.825,transform=fig.transFigure,
                                facecolor='white',edgecolor='#cbd7e5',zorder=-1))
    phase_ax=None
    if technique=='EIS':
        ax=fig.add_axes([.095,.51,.565,.32]);time_ax=fig.add_axes([.095,.335,.565,.12]);phase_ax=fig.add_axes([.095,.17,.565,.12],sharex=time_ax)
    elif technique in {'CV','LSV'}:
        ax=fig.add_axes([.095,.43,.565,.40]);time_ax=fig.add_axes([.095,.19,.565,.16])
    else: ax=fig.add_axes([.095,.19,.565,.64]);time_ax=None
    controls={};widgets=[]
    short_labels={'start_hz':'Start frequency (Hz)','stop_hz':'End frequency (Hz)',
                  'points':'Frequency points','amplitude_mVpp':'Excitation (mV p-p)',
                  'period_ms':'Min. interval (ms)','repeats':'Sweeps','log_grid':'Log grid (1=yes)',
                  'start_mV':'Start (mV)','peak_mV':'Vertex (mV)' if technique=='CV' else 'End (mV)',
                  'steps':'Points / cycle' if technique=='CV' else 'Points / sweep','scan_rate':'Scan rate (mV/s)','delay_ms':'Sample delay (ms)',
                  'cycles':'Cycles' if technique=='CV' else 'Sweeps','hold_ms':'Initial hold (ms)',
                  'duration_s':'Duration (s)','rate_hz':'Sampling frequency (Hz)',
                  'potential_mV':'Potential (mV)','base_mV':'Initial (mV)','step_mV':'Step (mV)'}
    sweep=technique in {'CV','LSV'}
    for i,(key,label,default) in enumerate(FIELDS[technique]):
        slot=i+1 if sweep and i>=2 else i
        column=slot%2;row=slot//2;x=.725+column*.125
        y=.724-row*.055 if sweep else .72-row*.065
        fig.text(x,y+.036,short_labels.get(key,label),fontsize=8.5,color='#526174')
        box=TextBox(fig.add_axes([x,y,.11,.03]),'',initial=str(settings[key]),
                    color='#f5f7fa',hovercolor='#edf2f7')
        controls[key]=box;widgets.append(box)
    fig.text(.725,.886,'Serial port',fontsize=9,color='#526174')
    port_box=TextBox(fig.add_axes([.725,.844,.235,.032]),'',initial=args.port or '',
                     color='#f5f7fa',hovercolor='#edf2f7')
    widgets.append(port_box)
    control_shift=(4-(len(FIELDS[technique])+1)//2)*.065
    if technique=='CA':
        control_shift-=.065
    fig.text(.725,.403+control_shift,'Session purpose',fontsize=9,color='#526174')
    purpose=TextBox(fig.add_axes([.725,.363+control_shift,.235,.032]),'',initial=session.purpose or 'experiment',
                    color='#f5f7fa',hovercolor='#edf2f7');widgets.append(purpose)
    fig.text(.725,.333+control_shift,'Session note',fontsize=9,color='#526174')
    note=TextBox(fig.add_axes([.725,.293+control_shift,.235,.032]),'',
                 color='#f5f7fa',hovercolor='#edf2f7');widgets.append(note)
    status_artist=fig.text(.075,.115,status,fontsize=9,color='#334155',wrap=True)
    info=fig.text(.725,(.18 if technique=='EIS' else .16)+control_shift,'',fontsize=8,color='#526174',va='top',wrap=True)

    def set_status(text):
        nonlocal status
        text=str(text)
        if text == status:
            return
        status=text;status_artist.set_text(status[:180]);fig.canvas.draw_idle()
        print('[dashboard] ' + status)

    def dialog(save=False):
        nonlocal last_save_directory
        default=filename(last_save_directory,technique,purpose.text) if save else last_save_directory
        if 'qt' in plt.get_backend().lower():
            # Use the same GUI toolkit as the live window. Creating a Tk root
            # inside a Qt application can terminate the Python process on macOS.
            from matplotlib.backends.qt_compat import QtWidgets
            parent=getattr(fig.canvas.manager, 'window', None)
            if save:
                selected,_=QtWidgets.QFileDialog.getSaveFileName(parent, 'Save session CSV', str(default), 'CSV files (*.csv)')
                if selected and not Path(selected).suffix:
                    selected += '.csv'
            else:
                selected,_=QtWidgets.QFileDialog.getOpenFileName(parent, 'Open session CSV', str(default), 'CSV files (*.csv)')
        else:
            from tkinter import Tk,filedialog
            root=Tk();root.withdraw()
            try:
                if save:
                    selected=filedialog.asksaveasfilename(title='Save session CSV',initialdir=str(default.parent),
                        initialfile=default.name,defaultextension='.csv',filetypes=[('CSV','*.csv')])
                else: selected=filedialog.askopenfilename(filetypes=[('CSV','*.csv')])
            finally: root.destroy()
        return Path(selected) if selected else None

    autosave=AutoSave(technique)
    recovery=fig.text(.075,.026,'Autosave ready  ·  ~/Potentiostat Data/Autosave',fontsize=8,color='#526174')

    def checkpoint(force=False,finish=False):
        try:
            count=autosave.poll()
            autosave.checkpoint(session,plot_state['settings'],force)
            if finish:
                count=autosave.finish() or count
            if count and autosave.enabled:
                recovery.set_color('#146655')
                recovery.set_text(f'Autosaved {count} samples  ·  ~/Potentiostat Data/Autosave/{autosave.path.name}')
                if not finish:
                    fig.canvas.draw_idle()
            return True
        except Exception as exc:
            recovery.set_color('#ad350e')
            recovery.set_text('Autosave failed. Use Save session. '+str(exc)[:70])
            print('[autosave]',exc)
            fig.canvas.draw_idle()
            return False

    def toggle_auto(event=None):
        autosave.enabled=not autosave.enabled
        auto_button.label.set_text('Autosave on' if autosave.enabled else 'Autosave off')
        recovery.set_text('Autosave ready  ·  ~/Potentiostat Data/Autosave' if autosave.enabled else 'Autosave off  ·  Use Save session to keep this recording')
        if autosave.enabled:
            checkpoint(True)
        fig.canvas.draw_idle()

    def export(event=None):
        nonlocal last_save_directory
        try:
            if not session.records:
                raise ValueError('No samples to export')
            if connection and (awaiting_start or session.state!='IDLE'):
                raise ValueError('Wait for IDLE before exporting')
            from matplotlib.backends.qt_compat import QtWidgets as qt
            parent=getattr(fig.canvas.manager,'window',None)
            runs=sorted({r['run'] for r in session.records})
            visible=[r for r in runs if r not in plot_state['settings']['hidden_runs']]
            choices={f'All runs ({len(runs)})':runs}
            if visible and visible!=runs:
                choices[f'Shown runs ({len(visible)})']=visible
            choices.update({f'Run {r}':[r] for r in runs})
            add_note()
            selection=export_dialog(parent,session,choices)
            if selection is None:
                return
            selected_runs,share_session,share_runs=selection
            name=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_')+technique+'.zip'
            selected,_=qt.QFileDialog.getSaveFileName(parent,'Export data ZIP',
                str(last_save_directory/name),'ZIP archive (*.zip)')
            if not selected:
                return
            path=Path(selected if selected.lower().endswith('.zip') else selected+'.zip')
            export_bundle(path,session,selected_runs,include_session_notes=share_session,
                          include_run_notes=share_runs)
            last_save_directory=path.parent
            set_status(f'Exported {len(selected_runs)} runs to {path.name}')
        except FileExistsError:
            set_status('Export already exists. Choose another filename.')
        except (ValueError,OSError,RuntimeError,ImportError,KeyError) as exc:
            set_status('Export failed. '+str(exc))

    def store_note(run, text):
        if not text:
            return
        if run is None:
            session.notes.append(text)
            message='Session note added'
        else:
            session.run_notes.setdefault(str(run),[]).append(text)
            message=f'Note added to Run {run}'
        session.purpose=purpose.text
        autosave.dirty=True
        checkpoint(True)
        if session.state=='REVIEW':
            message+=' · Save session under a new name to keep an annotated copy'
        set_status(message)

    def add_note(event=None):
        text=note.text.strip()
        if text:
            note.set_val('')
            store_note(None,text)

    def run_notes(event=None):
        result=note_dialog(getattr(fig.canvas.manager,'window',None),session)
        if result is not None:
            store_note(*result)

    selected_rtia=None
    resistor_values=None
    def connect(event=None):
        nonlocal selected_rtia
        selected_rtia=None
        nonlocal connection,buffer,connect_time,awaiting_start
        nonlocal received_bytes,raw_lines,metadata_timeout_reported
        try:
            if connection:
                # Reconnect closes a stream without implicitly starting/stopping the device.
                connection.close();connection=None
            current=list(serial.tools.list_ports.comports())
            candidates=[p.device for p in current if 'usbmodem' in p.device or 'usbserial' in p.device or p.device.startswith('COM')]
            port=port_box.text.strip() or None if port_box is not None else args.port
            if port is None:
                if len(candidates)!=1: raise ValueError('Set SERIAL_PORT in the experiment script; available ports are printed in the console')
                port=candidates[0]
            connection=serial.Serial(port,args.baud,timeout=0,write_timeout=1)
            buffer=b'';session.meta={};session.state='UNKNOWN';connect_time=time.monotonic();awaiting_start=False
            received_bytes=0;raw_lines=0;metadata_timeout_reported=False
            connection.write(b'M\n');set_status(f'Connected to {port}; waiting for firmware metadata')
            print(f'[serial] Opened {port} at {args.baud}; requested firmware metadata')
        except (ValueError,serial.SerialException,OSError) as exc:
            if connection: connection.close();connection=None
            set_status(str(exc))

    def start(event=None):
        nonlocal session,changed,awaiting_start
        try:
            if not connection: raise ValueError('Connect the device first')
            if not session.compatible: raise ValueError('Firmware does not match this experiment script; flash the matching build')
            if session.state!='IDLE' or awaiting_start: raise ValueError('Wait for IDLE, or press Stop before starting')
            values={key:box.text for key,box in controls.items()}
            if sweep:
                sync_grid()
                values['steps']=controls['steps'].text
            command=build_start(technique,values,rtia=selected_rtia,meta=session.meta)
            session.check_resistor=values==resistor_values
            # Preserve prior records until explicitly saved or cleared by the user.
            session.purpose=purpose.text
            session.pending_parameters=values
            connection.write(command);awaiting_start=True
            session.events.append({'arrival_time_s':time.monotonic(),'line':'PC_COMMAND,'+command.decode().strip()})
            changed=True;set_status('Start requested; waiting for device')
        except (ValueError,serial.SerialException,OSError) as exc: set_status(str(exc))

    def stop(event=None):
        nonlocal awaiting_start
        try:
            if not connection: raise ValueError('Device is disconnected; Stop could not be sent')
            connection.write(b'X\n');awaiting_start=False;set_status('Stop requested; waiting for device IDLE')
        except (ValueError,serial.SerialException,OSError) as exc:set_status(str(exc))

    def save(event=None):
        nonlocal last_save_directory
        try:
            add_note()
            if not session.records: raise ValueError('No samples to save')
            path=dialog(True)
            if path:
                if path.with_suffix('.png').exists(): raise ValueError('PNG already exists; choose a new session name')
                session.purpose=purpose.text
                session.plot_settings=dict(plot_state['settings'])
                save_session(path,session);fig.savefig(path.with_suffix('.png'),dpi=160)
                last_save_directory=path.parent;set_status(f'Saved {path.name} and PNG')
        except (ValueError,OSError,RuntimeError) as exc:set_status(str(exc))

    def review(event=None):
        nonlocal session,changed,autosave
        try:
            if connection: raise ValueError('Disconnect before reviewing a saved session')
            path=dialog()
            if path:
                loaded=load_session(path,technique)
                restored=validate_plot_settings({**plot_state['settings'],**loaded.plot_settings},technique)
                if not checkpoint(True,True):
                    set_status('Recovery write failed. Save manually before opening another session.')
                    autosave=AutoSave(technique)
                    autosave.dirty=True
                    return
                enabled=autosave.enabled
                autosave=AutoSave(technique)
                autosave.enabled=enabled
                recovery.set_text('Reviewing saved data  ·  Original file preserved')
                note.set_val('')
                purpose.set_val(loaded.purpose or 'experiment')
                session=loaded;plot_state['settings']=restored;changed=True;set_status(f'Reviewing {path.name}')
        except (ValueError,KeyError,OSError) as exc:set_status(str(exc))

    def overlay(event=None):
        nonlocal changed
        try:
            path=dialog()
            if path: overlays.append((path.name,load_reference(path,technique)));changed=True;set_status(f'Loaded {path.name}')
        except (ValueError,OSError) as exc:set_status(str(exc))

    def disconnect(event=None):
        nonlocal connection
        if connection:
            connection.close();connection=None
            checkpoint(True)
        set_status('Disconnected; device may still be running. Reconnect to send Stop.')

    if technique in {'CV','LSV'}:
        fig.text(.725,.705,'Step size (mV)',fontsize=8.5,color='#526174')
        step_box=TextBox(fig.add_axes([.725,.669,.11,.03]),'',initial='',
                         color='#f5f7fa',hovercolor='#edf2f7')
        widgets.append(step_box)
        preview=fig.text(.725,.544,'',fontsize=8,color='#526174',va='top')
        by_step=False

        def sync_grid():
            target=controls['steps'] if by_step else step_box
            # Do not let a derived value take over as the user's input.
            target.eventson=False
            try:
                count,actual=sweep_grid(technique,controls['start_mV'].text,
                    controls['peak_mV'].text,points=controls['steps'].text,
                    step_mv=step_box.text if by_step else None)
                target.set_val(str(count) if by_step else f'{actual:.8g}')
                return count,actual
            except ValueError:
                target.set_val('')
                raise
            finally:
                target.eventson=True

        def refresh_preview(source=None):
            nonlocal by_step
            if source in ('step_mv','steps'):
                by_step=source=='step_mv'
            preview.set_color('#526174')
            try:
                count,actual=sync_grid()
                values={key:box.text for key,box in controls.items()}
                rate=bounded(values['scan_rate'],1,1000,'Rate')
                period=actual*1000/rate
                rounded=by_step and not math.isclose(actual,finite(step_box.text))
                spacing=f'Using {actual:.6g} mV' if rounded else f'{actual:.6g} mV/step'
                lines=[spacing,f'{period:.4g} ms/step']
                if not 100<=period<=10000:
                    lines.append('Lower scan rate' if period<100 else 'Raise scan rate')
                    preview.set_color('#ae390e')
                elif finite(values['delay_ms'])>period-2:
                    lines.append('Reduce delay')
                    preview.set_color('#ae390e')
                else:
                    build_start(technique,values)
                    total=(period*count*integer(values['cycles'])+finite(values['hold_ms']))/1000
                    lines.append(f'~{total:.5g} s incl. hold')
                preview.set_text('\n'.join(lines))
            except ValueError as exc:
                preview.set_color('#ae390e')
                preview.set_text(str(exc) if len(str(exc))<=22 else 'Check settings')
            fig.canvas.draw_idle()

        for key,box in controls.items():
            box.on_text_change(lambda _,k=key:refresh_preview(k))
        step_box.on_text_change(lambda _:refresh_preview('step_mv'))
        refresh_preview()
    if technique in RANGE_BUILDS:
        y={'AMP':.655,'CA':.590}.get(technique,.504)
        fig.text(.85,y+.036,'Feedback RTIA',fontsize=8.5,color='#526174')
        range_button=Button(fig.add_axes([.85,y,.11,.03]),'Range…',color='#dceaf3')
        range_button.label.set_fontsize(9)
        widgets.append(range_button)
        feedback=fig.text(.075,.067,'',fontsize=9)
        def choose_range(event):
            nonlocal selected_rtia,resistor_values,by_step
            if awaiting_start or session.state=='RUNNING':
                set_status('Wait until the run finishes to change range.')
                return
            if not connection or session.state!='IDLE' or not session.compatible:
                set_status('Connect to the matching firmware and wait for IDLE to choose a range.')
                return
            result=range_dialog(getattr(fig.canvas.manager,'window',None),available_rtia(session.meta),selected_rtia,technique)
            if result is None:
                return
            selected_rtia,preset=result
            if preset and sweep:
                by_step=False
                resistor_values=dict(zip(controls,map(str,[-50,50,40,10,10,1,500])))
                for key,value in resistor_values.items():
                    controls[key].set_val(value)
            draw()
            set_status('Settings ready for the next Start. No command sent.')
        range_button.on_clicked(choose_range)

    buttons=[('Autosave on',toggle_auto,.725,.018),('Export data',export,.85,.018),
             ('Connect',connect,.725,.79),('Disconnect',disconnect,.85,.79),
             ('Start',start,.725,.452+control_shift),('Stop',stop,.85,.452+control_shift),
             ('Add note',add_note,.725,.237+control_shift),('Save session',save,.85,.237+control_shift),
             ('Review',review,.725,.185+control_shift),('Overlay',overlay,.85,.185+control_shift)]
    for label,callback,x,y in buttons:
        color=accent if label in {'Start','Save session','Connect'} else '#e8eef5'
        button=Button(fig.add_axes([x,y,.11,.035]),label,color=color,hovercolor=accent if label in {'Start','Save session','Connect'} else '#dce7f5')
        button.label.set_fontsize(9)
        if label=='Autosave on': auto_button=button
        if label in {'Start','Save session','Connect'}: button.label.set_color('white')
        button.on_clicked(callback);widgets.append(button)

    plot_state={'held':False,'settings':{
        'x_mode':'Auto' if technique in {'CV','LSV'} else 'From zero','y_mode':'Include zero','x_min':0.0,'x_max':60.0 if technique not in {'CV','LSV'} else 1.0,
        'y_min':0.0,'y_max':2.0 if technique=='OCP' else 20.0,'window_s':10.0,
        'style':'Line + points' if technique=='EIS' else 'Line','grid':True,'legend':True,'average_samples':1,'show_raw':False,
        'hidden_runs':[],'hidden_overlays':[]},'time_view':None,'phase_view':None,'navigating':False}
    if session.plot_settings:
        plot_state['settings']=validate_plot_settings({**plot_state['settings'],**session.plot_settings},technique)
    fig._ec_plot_state=plot_state
    def edit_plot(event=None):
        if 'qt' not in plt.get_backend().lower():
            set_status('Plot settings dialog requires QtAgg; run the experiment launcher.');return
        initial=dict(plot_state['settings'])
        if initial['x_mode']=='Auto':initial['x_min'],initial['x_max']=ax.get_xlim()
        if initial['y_mode']=='Auto':initial['y_min'],initial['y_max']=ax.get_ylim()
        selected=plot_settings_dialog(getattr(fig.canvas.manager,'window',None),technique,initial)
        if selected:
            plot_state['settings']=selected;draw()
            set_status('Plot settings applied'+(' · display held' if plot_state['held'] else ''))
    def overview(event=None):
        plot_state['settings'].update(x_mode='Auto' if technique in {'CV','LSV'} else 'From zero',y_mode='Include zero')
        plot_state['time_view']=None;plot_state['phase_view']=None;plot_state['held']=False;hold_button.label.set_text('Hold plot');draw();set_status('Overview — includes zero; raw samples retained')
    def auto_axes(event=None):
        plot_state['settings'].update(x_mode='Auto',y_mode='Auto',average_samples=1);plot_state['held']=False
        plot_state['time_view']=None;plot_state['phase_view']=None;hold_button.label.set_text('Hold plot');draw();set_status('Detail view — raw samples; automatic axes')
    def hold_plot(event=None):
        plot_state['held']=not plot_state['held']
        hold_button.label.set_text('Resume plot' if plot_state['held'] else 'Hold plot')
        if not plot_state['held']:draw()
        set_status('Display held; acquisition continues' if plot_state['held'] else 'Live display resumed')
    def manage_runs(event=None):
        if 'qt' not in plt.get_backend().lower():
            set_status('Run controls require QtAgg; use the normal dashboard launcher.');return
        from collections import Counter
        counts=Counter(r['run'] for r in session.records)
        selected=run_visibility_dialog(getattr(fig.canvas.manager,'window',None),sorted(counts.items()),
            [name for name,_ in overlays],plot_state['settings']['hidden_runs'],plot_state['settings']['hidden_overlays'])
        if selected is not None:
            plot_state['settings'].update(hidden_runs=selected[0],hidden_overlays=selected[1])
            plot_state['held']=False;hold_button.label.set_text('Hold plot');draw()
            set_status('Plot selection applied; all raw samples retained')
    toolbar=[('Plot settings',edit_plot),('Overview',overview),('Detail view',auto_axes),
             ('Hold plot',hold_plot),('Runs',manage_runs),('Run notes',run_notes)]
    for column,(label,callback) in enumerate(toolbar):
        button=Button(fig.add_axes([.075+column*.099,.86,.09,.032]),label,color='#dceaf3',hovercolor='#c3d9ec')
        button.label.set_fontsize(9);button.on_clicked(callback);widgets.append(button)
        if label=='Hold plot':hold_button=button

    def draw():
        if not plot_state['held'] and not plot_state['navigating']:
            ax.clear()
            opts=plot_state['settings']
            ax.set_facecolor('#ffffff')
            ax.set_prop_cycle(color=[accent]+[c for c in PALETTE if c!=accent])
            trace={'linewidth':1.5,'marker':'.' if opts['style']!='Line' else None,
                   'linestyle':'None' if opts['style']=='Points' else '-','markersize':4}
            if phase_ax:
                # Clear shared frequency axes on a linear scale before resetting limits.
                time_ax.set_xscale('linear')
            if time_ax:time_ax.clear()
            if phase_ax:phase_ax.clear()
            if technique=='EIS':
                ax.set_xlabel("Z′ (Ω)");ax.set_ylabel("−Z″ (Ω)")
                time_ax.set_xlabel('');time_ax.tick_params(labelbottom=False);time_ax.set_ylabel('|Z| (Ω)');time_ax.set_xscale('log');time_ax.set_yscale('log')
                phase_ax.set_xlabel('Frequency (Hz)');phase_ax.set_ylabel('Phase (°)');phase_ax.set_xscale('log')
            elif technique in {'CV','LSV'}:
                ax.set_xlabel('WE − RE potential (V)');ax.set_ylabel('Current (µA)')
                time_ax.set_xlabel('Time within sweep (s)');time_ax.set_ylabel('Current (µA)')
            else:
                ax.set_xlabel('Time (s)');ax.set_ylabel(ocp_voltage_label(session.meta) if technique=='OCP' else 'Current (µA)')
            if technique == 'OCP':
                ax.ticklabel_format(axis='y',style='plain',useOffset=False)
            shown=[r for r in session.records if r['run'] not in opts['hidden_runs']]
            shown_overlays=[(name,rows) for i,(name,rows) in enumerate(overlays) if i not in opts['hidden_overlays']]
            groups={}
            for record in shown:groups.setdefault((record['run'],record['sweep']),[]).append(record)
            if technique=='EIS':
                traces=[(f'Run {run}, sweep {sweep+1}',rows,False) for (run,sweep),rows in groups.items()]
                traces += [(name,rows,True) for name,rows in shown_overlays]
                for number,(name,rows,is_overlay) in enumerate(traces):
                    color=([accent]+[c for c in PALETTE if c!=accent])[number%len(PALETTE)]
                    style={**trace,'color':color}
                    if is_overlay:style['linestyle']='--'
                    ax.plot([r['zreal_ohm'] for r in rows],[-r['zimag_ohm'] for r in rows],label=name,**style)
                    time_ax.plot([r['frequency_hz'] for r in rows],[r['magnitude_ohm'] for r in rows],**style)
                    phase_ax.plot([r['frequency_hz'] for r in rows],[r['phase_deg'] for r in rows],**style)
            else:
                for (run,sweep),rows in groups.items():
                    x=[r['potential_mV']/1000 if technique in {'CV','LSV'} else r['time_ms']/1000 for r in rows]
                    key='voltage_V' if technique=='OCP' else 'current_uA'
                    y=display_values(rows,key,opts['average_samples'])
                    if opts['show_raw'] and opts['average_samples']>1:
                        ax.plot(x,[r[key] for r in rows],color=accent,alpha=.25,linewidth=.7)
                    ax.plot(x,y,**trace,label=f'Run {run}, sweep {sweep+1}' if technique in {'CV','LSV'} else f'Run {run}'+(f' · {opts["average_samples"]}-sample average' if opts['average_samples']>1 else ''))
                    if time_ax:time_ax.plot([r['time_ms']/1000 for r in rows],y,**trace)
                for name,rows in shown_overlays:
                    x=[r['potential_mV']/1000 if technique in {'CV','LSV'} else r['time_ms']/1000 for r in rows]
                    y=display_values(rows,'voltage_V' if technique=='OCP' else 'current_uA',opts['average_samples'])
                    ax.plot(x,y,'--',label=name,alpha=.8)
            if technique == 'OCP' and (shown or shown_overlays):
                values=[r['voltage_V'] for r in shown] + [r['voltage_V'] for _,rows in shown_overlays for r in rows]
                low,high=min(values),max(values)
                span=max(high-low,float(minimum_voltage_span))
                center=(low+high)/2
                ax.set_ylim(center-span*.55,center+span*.55)
            if opts['legend'] and (groups or shown_overlays):ax.legend(fontsize=8,loc='best')
            ax.grid(opts['grid'],alpha=.2) if opts['grid'] else ax.grid(False)
            if time_ax:time_ax.grid(opts['grid'],alpha=.2) if opts['grid'] else time_ax.grid(False)
            latest=shown[-1]['time_ms']/1000 if shown else None
            try:duration=finite(controls['duration_s'].text) if 'duration_s' in controls else 0
            except ValueError:duration=0  # A partially edited field must not interrupt live plotting.
            limits=opts
            if technique=='EIS' and opts['x_mode']=='From zero':
                ax.set_xlim(*zero_limits([r['zreal_ohm'] for r in shown]+[r['zreal_ohm'] for _,rows in shown_overlays for r in rows],10))
                limits={**opts,'x_mode':'Auto'}
            apply_plot_limits(ax,limits,latest,duration_s=duration,minimum_y_span=.5 if technique=='OCP' else 10)
            if technique=='EIS':
                # Nyquist axes share impedance units; preserve geometric scale.
                if opts['y_mode']=='Include zero':
                    box=ax.get_position();ratio=(box.height*fig.get_figheight())/(box.width*fig.get_figwidth())
                    xmin,xmax=ax.get_xlim();ymin,ymax=ax.get_ylim();span=max(ymax-ymin,(xmax-xmin)*ratio)
                    if ymin>=0:ax.set_ylim(0,span)
                    elif ymax<=0:ax.set_ylim(-span,0)
                    else:ax.set_ylim((ymin+ymax-span)/2,(ymin+ymax+span)/2)
                ax.set_aspect('equal',adjustable='box')
            if opts['y_mode']=='Include zero':ax.axhline(0,color='#6b8097',linewidth=.8,alpha=.5)
            if phase_ax:phase_ax.grid(opts['grid'],alpha=.2)
            if technique=='EIS':
                if plot_state['time_view']:
                    time_ax.set_xlim(*plot_state['time_view'][0]);time_ax.set_ylim(*plot_state['time_view'][1])
                if plot_state['phase_view']:
                    phase_ax.set_xlim(*plot_state['phase_view'][0]);phase_ax.set_ylim(*plot_state['phase_view'][1])
            elif time_ax:
                time_ax.set_xlim(left=0)
                if plot_state['time_view']:
                    time_ax.set_xlim(*plot_state['time_view'][0]);time_ax.set_ylim(*plot_state['time_view'][1])
            subtitle.set_text('Portable potentiostat · '+('display average: '+str(opts['average_samples'])+' samples' if opts['average_samples']>1 else 'raw trace')+' · all raw samples retained')
        if technique in RANGE_BUILDS:
            options=available_rtia(session.meta)
            if not connection or session.state=='UNKNOWN':
                caption='Range…'
            elif not options:
                caption='Fixed · setup…'
            else:
                caption=f'{(selected_rtia or 10000)/1000:g} kΩ  ▾'
            range_button.label.set_text(caption)
            message,warning=current_feedback(session)
            if not message and options:
                message='Select RTIA for the next run.'+(' Click the range for a resistor check.' if technique in {'CV','LSV'} else '')
            elif not message and connection and session.state=='IDLE':
                message=f'Fixed RTIA firmware. Flash {RANGE_BUILDS[technique]} for adjustable range.'
            feedback.set_text(message)
            feedback.set_color('#ae390e' if warning else '#245575')
        visible_runs={r['run'] for r in session.records if r['run'] not in plot_state['settings']['hidden_runs']}
        lines=[f'{len(session.records)} raw samples · {len(visible_runs)} runs shown',f'{len(session.warnings)} warnings',
               f'UART {args.baud} baud · {session.state}']
        frequency=recorded_frequency(session.meta,technique)
        if frequency is not None:lines.append(f'{"Impedance points" if technique=="EIS" else "Sampling frequency"} {frequency:.4g} Hz')
        if technique=='EIS' and session.records:
            r=session.records[-1];lines.append(f'Latest {r["frequency_hz"]:.5g} Hz')
            lines.append(f'|Z| {r["magnitude_ohm"]:.5g} Ω · phase {r["phase_deg"]:.4g}°')
        if technique == 'OCP' and session.records:
            values=[r['voltage_V'] for r in session.records]
            lines.append(f'Latest {values[-1]:.6f} V')
            lines.append(f'Peak-to-peak {(max(values)-min(values))*1e6:.1f} µV')
            if 'ADC_PGA_ENUM' in session.meta:
                gain=[1,1.5,2,4,9][int(session.meta['ADC_PGA_ENUM'])]
                step=float(session.meta.get('ADC_REFERENCE_V',1.82))*1.835/1.82/32768/gain*1e6
                lines.append(f'ADC code step ≈ {step:.1f} µV · gain {gain:g}')
        info.set_text('\n'.join(lines))
        fig.canvas.draw_idle()

    def navigation_press(event):
        mode=str(getattr(getattr(fig.canvas.manager,'toolbar',None),'mode','')).lower()
        if event.inaxes is not None and event.inaxes in [ax,time_ax,phase_ax] and any(word in mode for word in ('zoom','pan')):
            plot_state['navigating']=True;plot_state['navigation_axis']=event.inaxes
    def navigation_release(event):
        if not plot_state['navigating']:return
        plot_state['navigating']=False
        if plot_state.get('navigation_axis') is phase_ax and phase_ax is not None:
            plot_state['phase_view']=(phase_ax.get_xlim(),phase_ax.get_ylim())
        elif plot_state.get('navigation_axis') is time_ax and time_ax is not None:
            plot_state['time_view']=(time_ax.get_xlim(),time_ax.get_ylim())
        else:
            xlo,xhi=ax.get_xlim();ylo,yhi=ax.get_ylim()
            plot_state['settings'].update(x_mode='Fixed',x_min=xlo,x_max=xhi,y_mode='Fixed',y_min=ylo,y_max=yhi)
        set_status('Zoom/pan retained during acquisition; Overview resets the view')
    fig.canvas.mpl_connect('button_press_event',navigation_press)
    fig.canvas.mpl_connect('button_release_event',navigation_release)

    def tick(frame):
        nonlocal buffer,connection,changed,awaiting_start
        nonlocal received_bytes,raw_lines,metadata_timeout_reported
        force_save=False
        before=len(session.records)
        incoming=b""
        if connection:
            try:
                incoming=connection.read(min(connection.in_waiting,65536))
                received_bytes+=len(incoming)
                buffer+=incoming
                if len(buffer)>262144: raise ValueError('UART buffer exceeded limit; malformed stream')
                while b'\n' in buffer:
                    line,buffer=buffer.split(b'\n',1)
                    text=line.decode('ascii',errors='strict').strip()
                    if text and raw_lines < 8:
                        print('[UART] ' + text)
                        raw_lines+=1
                    try:session.feed(text)
                    except (ValueError,UnicodeError) as exc:session.warnings.append(str(exc))
                    if '_RUN_END,' in text:
                        force_save=True
                    # AMP reports its applied settings after RUN_BEGIN and before RUNNING.
                    if selected_rtia is not None and text in ('# CV_RUN_BEGIN','# CA_RUN_BEGIN','# AMP_STATE,RUNNING'):
                        if session.meta.get('RTIA_NOMINAL_OHM')!=str(selected_rtia):
                            session.run_info.setdefault(str(session.run),{})['range_mismatch']=True
                            session.warnings.append('RTIA selection not confirmed by firmware')
                            set_status('RTIA mismatch. Check firmware and saved metadata.')
                    if '_STATE,' in text or '_RUN_BEGIN' in text or '_ERROR,' in text:awaiting_start=False
                    if '_STATE,' in text:
                        set_status(f'{session.state} — {technique}; {len(session.warnings)} warnings')
                    if '_ERROR,' in text:set_status(text)
                    if text.startswith('# CA_TRANSFER_BEGIN,'):set_status('Acquisition complete — receiving buffered samples')
                    changed=True
                if time.monotonic()-connect_time>10 and not session.compatible and not metadata_timeout_reported:
                    metadata_timeout_reported=True
                    if received_bytes == 0:
                        set_status('Port open, but no UART bytes received. Check MCU is running, power, and UART wiring; then Connect again.')
                    else:
                        schema=session.meta.get('SCHEMA', 'not received')
                        set_status(f'UART received {received_bytes} bytes, but {technique} schema is {schema}. Check flashed image and baud; see [UART] lines.')
            except (serial.SerialException,OSError,ValueError,UnicodeError) as exc:
                connection.close();connection=None;session.warnings.append('Connection lost: '+str(exc));set_status('Connection lost: '+str(exc))
                force_save=True
        if len(session.records)>before or force_save or (connection and incoming and session.records):
            autosave.dirty=True
            session.purpose=purpose.text
        checkpoint(force_save)
        if changed:draw();changed=False
        return []

    def close(event):
        if connection:
            try:connection.write(b'X\n');connection.flush()
            except (serial.SerialException,OSError):pass
            connection.close()
        if session.state!='REVIEW' and session.records:
            session.purpose=purpose.text
            autosave.dirty=True
        checkpoint(True,True)
    fig.canvas.mpl_connect('close_event',close)
    animation=FuncAnimation(fig,tick,interval=150,cache_frame_data=False)
    fig._ec_keepalive=(animation,widgets)
    draw()
    if args.session: set_status("Reviewing "+Path(args.session).name)
    if auto_connect and not args.offline and not args.session:connect()
    plt.show()

if __name__=='__main__': main('CV')
