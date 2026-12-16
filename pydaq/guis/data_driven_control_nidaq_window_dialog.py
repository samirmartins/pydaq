import ast,time,threading,traceback
import numpy as np
from PySide6.QtCore import QObject,QThread,QTimer,Signal,Slot
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QSpinBox, QDoubleSpinBox, QAbstractSpinBox
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from scipy import signal as ss
from pydaq.utils.base import NIDAQ_AVAILABLE,is_nidaq_available,nidaqmx,TerminalConfiguration
from pydaq.utils.signals import Signal as PydaqSignal
from ..data_driven_control import DataDrivenControl,DataDrivenController,validate_beta
from ..uis.ui_PyDAQ_data_driven_control_nidaq_window_dialog import Ui_Dialog_Plot_Data_Driven_NIDAQ_Window
SAFE=0.0
from .ddc_matrix_inputs import install_matrix_inputs

class ExperimentStopped(Exception):
 """The user stopped the experiment while data was being collected."""

class Worker(QObject):
 state=Signal(str);status=Signal(str);progress=Signal(int);sample=Signal(object);ctl=Signal(object);designed=Signal(object);error=Signal(str);finished=Signal(object)
 def __init__(self,c):super().__init__();self.c=c;self.stop=threading.Event();self.data={k:[] for k in ['tc','uc','yc','tt','rr','yt','ut']};self.over=0;self._sp=float(c['sp']);self._sp_lock=threading.Lock()
 def update_setpoint(self,value):
  with self._sp_lock:self._sp=float(value)
 def current_setpoint(self):
  with self._sp_lock:return self._sp
 def halt(self):self.stop.set()
 def sim(self):
  # Plant coefficients are discrete-time q^-1 vectors, matching the GUI.
  b=np.asarray(self.c['pn'],dtype=float).reshape(-1);a=np.asarray(self.c['pd'],dtype=float).reshape(-1)
  if not np.all(np.isfinite(b)) or not np.all(np.isfinite(a)):raise ValueError('Simulated plant coefficients must be finite numbers.')
  b=np.trim_zeros(b,'b');a=np.trim_zeros(a,'b')
  if b.size==0 or np.all(b==0) or a.size==0 or a[0]==0:raise ValueError('Invalid simulated plant: numerator and denominator must be non-zero q^-1 coefficient vectors.')
  a0=a[0];a=a/a0;b=b/a0;poles=np.roots(a) if len(a)>1 else np.array([])
  if poles.size and np.any(np.abs(poles)>=1.0):raise ValueError('The selected discrete-time simulated plant is unstable (a pole is on or outside the unit circle). Check the denominator coefficients.')
  return [b,a,np.zeros(max(len(a),len(b))-1,dtype=float)]
 def simstep(self,u,s):
  b,a,zi=s;o,zf=ss.lfilter(b,a,[float(u)],zi=zi);s[2][:]=zf;value=float(o[0])
  if not np.isfinite(value):raise FloatingPointError('The simulated plant produced a non-finite output.')
  return value
 def wait(self,t):
  d=t-time.perf_counter();self.stop.wait(d) if d>0 else setattr(self,'over',self.over+1)
 @Slot()
 def run(self):
  ao=ai=None;rho=None
  try:
   c=self.c;simstate=self.sim() if c['simulate'] else None
   if not c['simulate']:
    ao=nidaqmx.Task();ai=nidaqmx.Task();ao.ao_channels.add_ao_voltage_chan(c['ao'],min_val=c['umin'],max_val=c['umax']);ai.ai_channels.add_ai_voltage_chan(c['ai'],terminal_config={'Diff':TerminalConfiguration.DIFF,'RSE':TerminalConfiguration.RSE,'NRSE':TerminalConfiguration.NRSE}[c['terminal']]);ao.write(SAFE)
   self.state.emit('COLLECTING');g=PydaqSignal(c['bits'],c['seed'],c['tb']);p=np.asarray(g.prbs_final(cycles=c['cycles'],ao_max=c['vmax']-c['vmin'])).ravel();p=np.resize(p,c['cycles'])+c['vmin'];start=time.perf_counter()
   for k,u in enumerate(p):
    if self.stop.is_set():raise ExperimentStopped
    u=float(np.clip(u,c['umin'],c['umax']));
    if c['simulate']:y=self.simstep(u,simstate)
    else:ao.write(u);y=float(ai.read())
    t=time.perf_counter()-start;self.data['tc'].append(t);self.data['uc'].append(u);self.data['yc'].append(y);self.sample.emit((k+1,c['cycles'],t,u,y));self.progress.emit(int(100*(k+1)/c['cycles']));self.wait(start+(k+1)*c['Ts'])
   if ao:ao.write(SAFE)
   y=np.asarray(self.data['yc']);
   if np.ptp(y)<.01:raise ValueError('Measured output is constant. NCbT was not executed.')
   self.state.emit('DESIGNING');d=DataDrivenControl(beta=c['beta'],setpoint=c['sp'],period=c['Ts']);rho=np.asarray(d.tune_ncbt_open_loop(self.data['uc'],self.data['yc'],c['numM'],c['denM'],c['Ts'],self.data['tc'],c['l'],c['beta']));ctrl=DataDrivenController(rho,c['beta']);self.designed.emit(rho)
   self.state.emit('CONTROLLING');self.progress.emit(0);n=int(c['ct']/c['Ts'])+1;u=SAFE;start=time.perf_counter()
   for k in range(n):
    if self.stop.is_set():break
    if c['simulate']:y=self.simstep(u,simstate)
    else:ao.write(u);y=float(ai.read())
    sp=self.current_setpoint();raw=ctrl.update(sp-y);u=float(np.clip(raw,c['umin'],c['umax']));t=time.perf_counter()-start;self.data['tt'].append(t);self.data['rr'].append(sp);self.data['yt'].append(y);self.data['ut'].append(u);self.ctl.emit((k+1,n,t,sp,y,u,self.over));self.progress.emit(int(100*(k+1)/n));self.wait(start+(k+1)*c['Ts'])
   self.state.emit('FINISHED');self.finished.emit({'rho':rho,'data':self.data})
  except ExperimentStopped:self.state.emit('STOPPED');self.finished.emit({'rho':rho,'data':self.data})
  except Exception as e:traceback.print_exc();self.error.emit(f'{type(e).__name__}: {e}');self.finished.emit({'rho':rho,'data':self.data})
  finally:
   if ao is not None:
    try:ao.write(SAFE)
    except Exception:pass
    try:ao.close()
    except Exception:pass
   if ai is not None:
    try:ai.close()
    except Exception:pass
class Data_Driven_Control_NIDAQ_Window_Dialog(QDialog,Ui_Dialog_Plot_Data_Driven_NIDAQ_Window):
 def __init__(self,parent=None):
  super().__init__(parent);self.setupUi(self);install_matrix_inputs(self,[('edit_num_M','vector'),('edit_den_M','vector'),('edit_beta','beta')]);self._style_numeric_controls();self._close_requested=False;self.worker=self.thread=None;self.result=None;self.cfg0={};self.dp={k:[] for k in ['tc','uc','yc','tt','rr','yt','ut']};self.makeplots();self.button_refresh.clicked.connect(self.refresh);self.combo_device.currentIndexChanged.connect(self.channels);self.button_start.clicked.connect(self.start);self.button_stop.clicked.connect(self.stop);self.spin_setpoint.valueChanged.connect(self._setpoint_changed);self.button_close.clicked.connect(self.close);self.button_browse.clicked.connect(self.browse);self.refresh();self.timer=QTimer(self);self.timer.timeout.connect(self.draw);self.timer.start(150)
 def _style_numeric_controls(self):
  # Explicit local QSS overrides the global PYDAQ style for these controls.
  # Separate up/down subcontrols occupy the upper and lower half.
  arrow_style = """
  QSpinBox, QDoubleSpinBox {
      background-color: #4d4d4d;
      color: white;
      border: 1px solid #a6a6a6;
      min-height: 28px;
      padding-right: 20px;
  }
  QSpinBox::up-button, QDoubleSpinBox::up-button {
      subcontrol-origin: padding;
      subcontrol-position: top right;
      width: 17px;
      height: 13px;
      background-color: #004f00;
      border-top: 1.5px solid #7fa77f;
      border-left: 1.5px solid #7fa77f;
      border-bottom: 1.5px solid #000000;
      border-right: 1.5px solid #000000;
  }
  QSpinBox::down-button, QDoubleSpinBox::down-button {
      subcontrol-origin: padding;
      subcontrol-position: bottom right;
      width: 17px;
      height: 13px;
      background-color: #004f00;
      border-top: 1.5px solid #7fa77f;
      border-left: 1.5px solid #7fa77f;
      border-bottom: 1.5px solid #000000;
      border-right: 1.5px solid #000000;
  }
  QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
      image: url(:/imgs/imgs/drop_up_arrow.png);
      width: 9px;
      height: 7px;
  }
  QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
      image: url(:/imgs/imgs/drop_down_arrow.png);
      width: 9px;
      height: 7px;
  }
  QSpinBox::up-button:hover, QSpinBox::down-button:hover,
  QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {
      background-color: #003200;
  }
  """
  for box in self.findChildren(QSpinBox) + self.findChildren(QDoubleSpinBox):
   box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
   box.setMinimumHeight(32)
   box.setStyleSheet(arrow_style)

 def makeplots(self):
  # NI-DAQ: measured analog output and control voltage; no PWM plot.
  self.f1=Figure(figsize=(7,5),facecolor='#404040')
  self.c1=FigureCanvas(self.f1)
  self.prbs_plot_layout.addWidget(self.c1)
  self.a1=self.f1.add_subplot(111)
  self.f2=Figure(figsize=(7,5),facecolor='#404040')
  self.c2=FigureCanvas(self.f2)
  self.control_plot_layout.addWidget(self.c2)
  self.a2=self.f2.add_subplot(211)
  self.a3=self.f2.add_subplot(212)
  self.f1.tight_layout(pad=2.0)
  self.f2.tight_layout(pad=2.0,h_pad=2.0)
  self._style_plot_axes([self.a1,self.a2,self.a3])

 @staticmethod
 def _style_plot_axes(axes):
  for ax in axes:
   ax.set_facecolor('#404040')
   ax.tick_params(colors='white')
   for spine in ax.spines.values():spine.set_color('white')
   ax.xaxis.label.set_color('white')
   ax.yaxis.label.set_color('white')
   ax.title.set_color('white')

 @staticmethod
 def _plot_legend(ax):
  legend=ax.legend(loc='best',framealpha=0.85)
  if legend:
   legend.get_frame().set_facecolor('#404040')
   legend.get_frame().set_edgecolor('#a6a6a6')
   for text in legend.get_texts():text.set_color('white')

 def refresh(self):
  self.combo_device.clear();
  if is_nidaq_available():
   for d in nidaqmx.system.System.local().devices:self.combo_device.addItem(f'{d.product_type} ({d.name})',d.name)
  self.channels()
 def channels(self):
  self.combo_ai.clear();self.combo_ao.clear();n=self.combo_device.currentData()
  if NIDAQ_AVAILABLE and n:
   d=nidaqmx.system.device.Device(n);self.combo_ai.addItems(d.ai_physical_chans.channel_names);self.combo_ao.addItems(d.ao_physical_chans.channel_names)
 def set_parameters(self,device,ai,ao,terminal,Ts,sp,beta,numM,denM,l,simulate,pn,pd,path='',save=False):
  self.cfg0=dict(device=device,ai=ai,ao=ao,terminal=terminal,Ts=Ts,sp=sp,beta=beta,numM=numM,denM=denM,l=l,simulate=simulate,pn=pn,pd=pd)
  if device:
   idx=self.combo_device.findData(device)
   if idx>=0:self.combo_device.setCurrentIndex(idx)
  if ai:self.combo_ai.setCurrentText(str(ai))
  if ao:self.combo_ao.setCurrentText(str(ao))
  self.edit_path.setText(path);self.check_save.setChecked(save);self.spin_ts.setValue(Ts);self.spin_setpoint.setValue(sp);self.combo_terminal.setCurrentText(terminal);self.edit_beta.setPlainText(repr(beta));self.edit_num_M.setText(repr(np.asarray(numM,dtype=float).tolist()));self.edit_den_M.setText(repr(np.asarray(denM,dtype=float).tolist()));self.spin_l.setValue(int(l))
 def cfg(self):
  c=self.cfg0.copy();c.update(device=self.combo_device.currentData(),ai=self.combo_ai.currentText(),ao=self.combo_ao.currentText(),terminal=self.combo_terminal.currentText(),Ts=self.spin_ts.value(),sp=self.spin_setpoint.value(),beta=ast.literal_eval(self.edit_beta.toPlainText()),numM=ast.literal_eval(self.edit_num_M.text()),denM=ast.literal_eval(self.edit_den_M.text()),l=self.spin_l.value(),bits=self.spin_prbs_bits.value(),seed=self.spin_prbs_seed.value(),tb=self.spin_var_tb.value(),cycles=int(self.spin_collection_time.value()/self.spin_ts.value())+1,vmin=self.spin_vmin.value(),vmax=self.spin_vmax.value(),umin=self.spin_umin.value(),umax=self.spin_umax.value(),ct=self.spin_control_time.value(),pn=np.asarray(ast.literal_eval(c.get('pn','[1]')),float),pd=np.asarray(ast.literal_eval(c.get('pd','[1,1]')),float));validate_beta(c['beta']);return c
 def _setpoint_changed(self,value):
  if self.worker is not None:self.worker.update_setpoint(value)
 def start(self):
  if self.thread is not None and self.thread.isRunning():return
  try:c=self.cfg()
  except Exception as e:QMessageBox.warning(self,'Configuration',str(e));return
  for k in self.dp:self.dp[k]=[]
  self.worker=Worker(c);self.thread=QThread(self);self.worker.moveToThread(self.thread);self.thread.started.connect(self.worker.run);self.worker.state.connect(self.state);self.worker.status.connect(self.label_status.setText);self.worker.progress.connect(self.progressBar.setValue);self.worker.sample.connect(self.sample);self.worker.ctl.connect(self.control);self.worker.designed.connect(self.show_rho);self.worker.error.connect(self.worker_error);self.worker.finished.connect(self.done);self.worker.finished.connect(self.thread.quit);self.worker.finished.connect(self.worker.deleteLater);self.thread.finished.connect(self._thread_finished);self.thread.finished.connect(self.thread.deleteLater);self.button_start.setEnabled(False);self.button_stop.setEnabled(True);self.thread.start()
 @Slot(str)
 def worker_error(self,e):QMessageBox.critical(self,'NI-DAQ',e)
 @Slot(object)
 def show_rho(self,r):self.edit_rho.setPlainText(np.array2string(r))
 def state(self,s):self.label_state.setText(s);self.tabs.setCurrentWidget(self.tab_prbs if s=='COLLECTING' else self.tab_ncbt if s=='DESIGNING' else self.tab_control)
 def sample(self,v):k,n,t,u,y=v;self.dp['tc'].append(t);self.dp['uc'].append(u);self.dp['yc'].append(y)
 def control(self,v):k,n,t,r,y,u,o=v;self.dp['tt'].append(t);self.dp['rr'].append(r);self.dp['yt'].append(y);self.dp['ut'].append(u);self.label_current_y.setText(f'{y:.4f} V');self.label_current_u.setText(f'{u:.4f} V');self.label_overruns.setText(str(o))
 def stop(self):
  if self.worker:self.worker.halt()
 def done(self,r):
  self.result=r;self.button_start.setEnabled(True);self.button_stop.setEnabled(False)
  if self.check_save.isChecked() and self.edit_path.text().strip():self.save_data(self.edit_path.text().strip())
 def save_data(self,path):
  from pathlib import Path
  out=Path(path);out.mkdir(parents=True,exist_ok=True)
  if not self.result:return
  for name,values in self.result.get('data',{}).items():np.savetxt(out/f'{name}.dat',np.asarray(values),delimiter=',')
  if self.result.get('rho') is not None:np.savetxt(out/'rho.dat',np.asarray(self.result['rho']),delimiter=',')
  (out/'beta.txt').write_text(self.edit_beta.toPlainText(),encoding='utf-8')
 def browse(self):
  p=QFileDialog.getExistingDirectory(self,'Output directory');self.edit_path.setText(p) if p else None
 def draw(self):
  # Match the Arduino dark plot styling while keeping NI-DAQ signals.
  for ax in (self.a1,self.a2,self.a3):ax.clear()
  self._style_plot_axes([self.a1,self.a2,self.a3])
  self.a1.plot(self.dp['tc'],self.dp['uc'],label='Input u',color='#33aaff',linewidth=1.5)
  self.a1.plot(self.dp['tc'],self.dp['yc'],label='Output y',color='#ff5555',linewidth=1.5)
  self.a1.set_xlabel('Time (s)')
  self.a1.set_ylabel('Voltage (V)')
  self._plot_legend(self.a1)
  self.a2.plot(self.dp['tt'],self.dp['rr'],label='Reference',color='#66ff66',linewidth=1.5)
  self.a2.plot(self.dp['tt'],self.dp['yt'],label='Measurement',color='#ff5555',linewidth=1.5)
  self.a2.set_ylabel('Voltage (V)')
  self._plot_legend(self.a2)
  self.a3.plot(self.dp['tt'],self.dp['ut'],label='Control u',color='#33aaff',linewidth=1.5)
  self.a3.set_xlabel('Time (s)')
  self.a3.set_ylabel('Control u (V)')
  self._plot_legend(self.a3)
  self.c1.draw_idle()
  self.c2.draw_idle()

 @Slot()
 def _thread_finished(self):
  self.worker=None
  self.thread=None
  if self._close_requested:
   QTimer.singleShot(0,self.close)

 def closeEvent(self,event):
  if self.thread is not None and self.thread.isRunning():
   if not self._close_requested:
    self._close_requested=True
    self.label_status.setText('Stopping experiment and releasing NI-DAQ tasks...')
    self.button_close.setEnabled(False)
    self.button_start.setEnabled(False)
    self.stop()
   event.ignore()
   return
  self.timer.stop()
  event.accept()