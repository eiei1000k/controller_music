import {COLORS,DRUMS,id,midiName,pitchMidi,fromSong,toSong,fits,blankSong,nextDevice,secondsToBeats,beatsToSeconds,songEndBeat,eventIndexAt} from './model.js';
import {setupControls,createPreviewOutput,createNoteAuditioner,installRulerDrag} from './controls.js';

const $=s=>document.getElementById(s), canvas=$('roll'), ctx=canvas.getContext('2d'), scroller=$('roll-scroller');
const arrange=$('arrange'), arrangeCtx=arrange.getContext('2d'), arrangeScroller=$('arrange-scroller');
const LANE=60, ARRANGE_PAD=16;
let arrangeZoom=24;
const STORE='controller-music-studio-v1', KEY=66, TOP=28, ROW=22;
let model=fromSong(blankSong()), active=0, selected=null, undo=[], redo=[], knownDevices=[], gesture=null;
let zoom=64, grid=.25, running=false, previewing=false, audio=null, previewTimer=null, oscillators=new Set();
let previewStart=0, score=null, previewIndexes=[], playBeat=0, frame=null, pending=false, playbackMeta=null;
let seekDrag=false,seeking=false,transportRevision=0,auditioner=null,auditionRevision=0,auditionTimer=null;
let hardwareClock={elapsed:0,at:0,state:'preparing',duration:0};
let previewOutput=null;
const controls=setupControls({
  onVolume(value){previewOutput?.setVolume(value);},
  onStorageError(){message('パネル比率と試聴音量を保存できません。この画面では引き続き使用できます。',true);}
});
const track=()=>model.tracks[active], note=()=>track()?.events.find(n=>n.id===selected);
function ensureAudio(){
  if(!audio){audio=new AudioContext();previewOutput=createPreviewOutput(audio,controls.getVolume());auditioner=createNoteAuditioner(audio,previewOutput.node);}
  return audio.resume();
}
function audition(n){
  if(running||pending||seekDrag)return;
  const midi=pitchMidi(n.pitch),hz=midi===null?({K:150,S:360,H:950,T:220})[n.pitch.toUpperCase()]:440*2**((midi-69)/12);
  const level=Math.min(n.amp??track().amp??model.meta.default_amp,.35)*.25;
  const revision=++auditionRevision;clearTimeout(auditionTimer);
  ensureAudio().then(()=>{
    if(revision!==auditionRevision||running||pending)return;
    auditioner.play(hz,level);
    auditionTimer=setTimeout(()=>{if(revision===auditionRevision&&!running&&!pending)audio.suspend().catch(()=>{});},300);
  }).catch(e=>message(`音符を試聴できません: ${e.message}`,true));
}
function trackColor(t,index=0){return t.device.startsWith('L')?COLORS[0]:t.device.startsWith('R')?COLORS[1]:COLORS[index%COLORS.length];}
function selectTrack(index){active=index;selected=null;render();viewStart();}
function message(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
async function api(path,data){
  const response=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const value=await response.json();if(!response.ok)throw Error(value.error||'処理に失敗しました');return value;
}
function on(id,event,handler){$(id).addEventListener(event,e=>Promise.resolve().then(()=>handler(e)).catch(error=>message(error.message,true)));}
function checkpoint(){undo.push(structuredClone(model));if(undo.length>60)undo.shift();redo=[];}
function persist(){
  try{localStorage.setItem(STORE,JSON.stringify(toSong(model)));$('save-state').textContent='このブラウザーに自動保存済み';}
  catch(error){$('save-state').textContent='自動保存できません。JSONを保存してください';message(error.message,true);}
}
function change(fn){
  if(running||pending){message('編集は演奏停止後に行ってください');render();return;}
  checkpoint();try{fn();toSong(model);}catch(error){model=undo.pop();render();throw error;}
  persist();render();
}
function options(select,items,value){select.replaceChildren(...items.map(([v,text])=>{const o=document.createElement('option');o.value=v;o.textContent=text;return o;}));select.value=value;}
function rows(){return track().mode==='drums'?DRUMS:[...Array(132)].map((_,i)=>midiName(131-i));}
function rowOf(pitch){const midi=pitchMidi(pitch);return track().mode==='drums'?DRUMS.indexOf(pitch.toUpperCase()):midi===null?-1:131-midi;}
function viewStart(){
  const notes=track().events.filter(e=>pitchMidi(e.pitch)!==null);
  const midi=notes.length?pitchMidi(notes[Math.floor(notes.length/2)].pitch):64;
  scroller.scrollTop=track().mode==='drums'?0:Math.max(0,(131-midi)*ROW-scroller.clientHeight/2);
}
function render(){
  active=Math.max(0,Math.min(active,model.tracks.length-1));
  document.documentElement.style.setProperty('--accent',trackColor(track(),active));
  $('inspector-channel').textContent=track().device;
  $('title').value=model.meta.title;$('bpm').value=model.meta.bpm;
  $('track-count').textContent=`${model.tracks.length} TRACKS`;
  $('tracks').replaceChildren(...model.tracks.map((t,i)=>{
    const b=document.createElement('button');b.className='track'+(i===active?' active':'');
    b.style.setProperty('--track-color',trackColor(t,i));
    b.setAttribute('aria-pressed',String(i===active));
    b.title=`${t.name} / ${t.device}`;
    const swatch=document.createElement('span');swatch.className='swatch';
    const number=document.createElement('span');number.className='track-number';number.textContent=String(i+1);
    const icon=document.createElement('span');icon.className='track-icon';icon.textContent=t.mode==='drums'?'▦':'♫';icon.setAttribute('aria-hidden','true');
    const title=document.createElement('span');title.className='track-title';title.textContent=t.name;
    const small=document.createElement('small');small.textContent=`${t.mode==='drums'?'パーカッション':'HD振動'} · ${t.events.length} notes`;title.append(small);
    const channel=document.createElement('span');channel.className='channel';channel.textContent=t.device;
    b.append(swatch,number,icon,title,channel);b.onclick=()=>selectTrack(i);return b;
  }));
  $('track-heading').textContent=track().name;$('track-name').value=track().name;
  const names=new Set([track().device,...knownDevices.map(d=>d.name)]);
  for(let i=1;i<=8;i++)for(const side of ['L','R','P'])names.add(side+i);
  options($('device'),[...names].map(n=>[n,n+(knownDevices.some(d=>d.name===n)?' · 接続済み':'')]),track().device);
  $('mode').value=track().mode;
  $('amp').value=track().amp??model.meta.default_amp;$('amp-value').value=Number($('amp').value).toFixed(2);
  $('compensation').checked=track().amp_compensation??model.meta.amp_compensation;
  $('roll-mode').textContent=track().mode==='drums'?'PERCUSSION':'MELODIC';
  $('undo').disabled=!undo.length||running;$('redo').disabled=!redo.length||running;
  $('remove-track').disabled=model.tracks.length<=1||running;
  $('preview').disabled=running||pending;$('play').disabled=running||pending;
  $('preview').setAttribute('aria-pressed',String(previewing));$('play').setAttribute('aria-pressed',String(running&&!previewing));
  if(!running&&!pending){playBeat=Math.min(playBeat,songEndBeat(model));setClock(beatsToSeconds(playBeat,model.meta),'STOPPED');}
  renderNote();renderTempos();resize();resizeArrangement();
}
function renderNote(){
  const n=note();$('note-fields').disabled=!n||running;$('note-empty').hidden=!!n;
  const pitches=[...Array(132)].map((_,i)=>midiName(i)).concat(DRUMS);
  if(n&&!pitches.includes(n.pitch))pitches.push(n.pitch);
  if(!$('note-pitch').options.length||(n&&![...$('note-pitch').options].some(o=>o.value===n.pitch)))options($('note-pitch'),pitches.map(p=>[p,({K:'K · キック',S:'S · スネア',H:'H · ハイハット',T:'T · タム'})[p]||p]),n?.pitch??'C4');
  $('note-pitch').value=n?.pitch??'C4';
  $('note-start').value=n?+n.start.toFixed(5):'';$('note-duration').value=n?+n.duration.toFixed(5):'';$('note-amp').value=n?.amp??'';
  $('selection-info').textContent=n?`${n.pitch} · ${+n.start.toFixed(3)} 拍から · ${+n.duration.toFixed(3)} 拍`:'音符を配置して演奏を作成';
}
function renderTempos(){
  const tempos=model.meta.tempo_map??[];
  if(!tempos.length){$('tempo-map').textContent='一定テンポ · BPM欄で変更';return;}
  $('tempo-map').replaceChildren(...tempos.map((t,i)=>{
    const el=document.createElement('div');el.className='tempo-item';
    const at=document.createElement('input');at.type='number';at.min='0';at.step='.25';at.value=t.at;at.title='開始位置（拍・0始まり）';at.setAttribute('aria-label','テンポ変更の開始拍');
    const bpm=document.createElement('input');bpm.type='number';bpm.min='1';bpm.max='1000';bpm.value=t.bpm;bpm.setAttribute('aria-label','変更後のBPM');
    const del=document.createElement('button');del.textContent='×';del.title='テンポ変更を削除';
    function edit(key,value){try{change(()=>{
      if(!Number.isFinite(value)||value<(key==='at'?0:1)||(key==='bpm'&&value>1000))throw Error('テンポの値が不正です');
      if(key==='at'&&tempos.some((x,j)=>i!==j&&x.at===value))throw Error('同じ位置にテンポ変更があります');
      model.meta.tempo_map[i][key]=value;
    });}catch(e){message(e.message,true);}}
    at.onchange=()=>edit('at',Number(at.value));bpm.onchange=()=>edit('bpm',Number(bpm.value));
    del.onclick=()=>change(()=>{model.meta.tempo_map.splice(i,1);});el.append('拍',at,'BPM',bpm,del);return el;
  }));
}
function songBeats(){let end=16;for(const t of model.tracks){end=Math.max(end,t.end??0);for(const n of t.events)end=Math.max(end,n.start+n.duration);}return end;}
function resize(){
  const beats=Math.ceil((songBeats()+4)/16)*16;
  $('roll-space').style.width=`${KEY+beats*zoom}px`;$('roll-space').style.height=`${TOP+rows().length*ROW}px`;
  const w=scroller.clientWidth,h=scroller.clientHeight,dpr=Math.min(devicePixelRatio||1,2);
  canvas.style.width=`${w}px`;canvas.style.height=`${h}px`;canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
  ctx.setTransform(dpr,0,0,dpr,0,0);$('song-length').textContent=`${Math.ceil(songBeats()/4)} BARS · 4/4 GRID`;draw();
}
function draw(){
  const w=scroller.clientWidth,h=scroller.clientHeight,sx=scroller.scrollLeft,sy=scroller.scrollTop;
  const pitches=rows();ctx.clearRect(0,0,w,h);ctx.fillStyle='#272729';ctx.fillRect(0,0,w,h);
  ctx.font='10px ui-monospace, monospace';
  const first=Math.max(0,Math.floor(sy/ROW)),last=Math.min(pitches.length,Math.ceil((sy+h)/ROW));
  for(let i=first;i<last;i++){
    const y=TOP+i*ROW-sy;if(y+ROW<TOP)continue;
    ctx.fillStyle=pitches[i].includes('#')?'#272729':'#303033';ctx.fillRect(KEY,y,w-KEY,ROW);
    ctx.strokeStyle='#202022';ctx.beginPath();ctx.moveTo(KEY,y+ROW);ctx.lineTo(w,y+ROW);ctx.stroke();
  }
  const step=zoom*grid<12?Math.ceil(12/(zoom*grid))*grid:grid;
  for(let beat=Math.floor(sx/zoom/step)*step;KEY+beat*zoom-sx<w;beat+=step){
    const x=KEY+beat*zoom-sx;if(x<KEY)continue;
    ctx.strokeStyle=Math.abs(beat%4)<1e-7?'#62626a':Math.abs(beat%1)<1e-7?'#43434a':'#37373c';
    ctx.beginPath();ctx.moveTo(x,TOP);ctx.lineTo(x,h);ctx.stroke();
  }
  ctx.save();ctx.beginPath();ctx.rect(KEY,TOP,w-KEY,h-TOP);ctx.clip();
  for(const n of track().events){
    const row=rowOf(n.pitch);if(row===null||row<0||!Number.isFinite(row))continue;
    const x=KEY+n.start*zoom-sx,y=TOP+row*ROW-sy+2,nw=Math.max(3,n.duration*zoom-2);
    if(x+nw<KEY||x>w||y+ROW<TOP||y>h)continue;
    ctx.fillStyle=trackColor(track(),active);ctx.globalAlpha=n.id===selected?1:.82;
    ctx.fillRect(x+1,y,nw,ROW-4);ctx.globalAlpha=1;
    if(n.id===selected){ctx.strokeStyle='#ffffff';ctx.lineWidth=1;ctx.strokeRect(x+1.5,y+.5,nw-1,ROW-5);}
    if(nw>26){ctx.fillStyle='#12171b';ctx.fillText(n.pitch,x+6,y+13);}
    ctx.fillStyle='#172027';ctx.fillRect(x+nw-3,y+4,1,ROW-12);
  }
  ctx.restore();
  for(let i=first;i<last;i++){
    const y=TOP+i*ROW-sy;if(y+ROW<TOP)continue;
    const black=pitches[i].includes('#');
    ctx.fillStyle=black?'#19191c':'#c3c3c8';ctx.fillRect(0,y,KEY-1,ROW-1);
    if(black){ctx.fillStyle='#38383d';ctx.fillRect(0,y+ROW-4,KEY-10,2);}
    ctx.fillStyle=black?'#a8a8b4':'#36363e';ctx.fillText(pitches[i],18,y+14);
  }
  ctx.fillStyle='#38383d';ctx.fillRect(0,0,w,TOP);ctx.fillStyle='#c6c6d0';
  for(let beat=Math.floor(sx/zoom/4)*4;KEY+beat*zoom-sx<w;beat+=4){const x=KEY+beat*zoom-sx;if(x>=KEY)ctx.fillText(String(beat/4+1).padStart(2,'0'),x+7,18);}
  ctx.fillStyle='#38383d';ctx.fillRect(0,0,KEY,TOP);ctx.fillStyle='#a2a2ae';ctx.fillText('NOTE',16,18);
  if(playBeat!==null){const x=KEY+playBeat*zoom-sx;if(x>=KEY&&x<w){ctx.fillStyle='#f4f6ed';ctx.fillRect(x,TOP,1,h-TOP);ctx.beginPath();ctx.moveTo(x-4,TOP-7);ctx.lineTo(x+4,TOP-7);ctx.lineTo(x,TOP);ctx.fill();}}
}
function resizeArrangement(){
  const beats=Math.ceil((songBeats()+4)/16)*16;
  $('arrange-space').style.width=`${ARRANGE_PAD+beats*arrangeZoom}px`;
  $('arrange-space').style.height=`${Math.max(TOP+model.tracks.length*LANE,arrangeScroller.clientHeight)}px`;
  const w=arrangeScroller.clientWidth,h=arrangeScroller.clientHeight,dpr=Math.min(devicePixelRatio||1,2);
  arrange.style.width=`${w}px`;arrange.style.height=`${h}px`;arrange.width=Math.round(w*dpr);arrange.height=Math.round(h*dpr);
  arrangeCtx.setTransform(dpr,0,0,dpr,0,0);
  $('tracks-scroll').style.paddingBottom=`${arrangeScroller.offsetHeight-h}px`;
  drawArrangement();updateArrangementPlayhead();
}
function drawArrangement(){
  const c=arrangeCtx,w=arrangeScroller.clientWidth,h=arrangeScroller.clientHeight,sx=arrangeScroller.scrollLeft,sy=arrangeScroller.scrollTop;
  c.clearRect(0,0,w,h);c.fillStyle='#222224';c.fillRect(0,0,w,h);c.font='10px -apple-system, sans-serif';
  const first=Math.max(0,Math.floor(sy/LANE)),last=Math.min(model.tracks.length,Math.ceil((sy+h)/LANE));
  for(let i=first;i<last;i++){
    const y=TOP+i*LANE-sy;c.fillStyle=i===active?'#36363b':i%2?'#29292c':'#2c2c2f';c.fillRect(0,y,w,LANE);
    c.fillStyle='#1d1d20';c.fillRect(0,y+LANE-1,w,1);
  }
  const barStep=arrangeZoom<12?8:4;
  for(let beat=Math.floor(sx/arrangeZoom/barStep)*barStep;ARRANGE_PAD+beat*arrangeZoom-sx<w;beat+=barStep){
    const x=ARRANGE_PAD+beat*arrangeZoom-sx;c.fillStyle='#414147';c.fillRect(x,TOP,1,h-TOP);
  }
  c.save();c.beginPath();c.rect(0,TOP,w,h-TOP);c.clip();
  for(let i=first;i<last;i++){
    const t=model.tracks[i],y=TOP+i*LANE-sy+6,x=ARRANGE_PAD-sx;
    let end=Math.max(t.end??0,4),lo=48,hi=72;
    for(const n of t.events){end=Math.max(end,n.start+n.duration);const pitch=pitchMidi(n.pitch)??(36+DRUMS.indexOf(n.pitch)*4);lo=Math.min(lo,pitch);hi=Math.max(hi,pitch);}
    const width=end*arrangeZoom-2,color=trackColor(t,i);
    if(x+width<0||x>w)continue;
    // One region represents one existing part; miniature notes come from its actual score.
    c.fillStyle=color;c.globalAlpha=t.events.length?(i===active?.78:.57):.12;c.fillRect(x,y,width,LANE-12);c.globalAlpha=1;
    c.strokeStyle=i===active?color:'#ffffff24';c.strokeRect(x+.5,y+.5,width-1,LANE-13);
    c.fillStyle=color;c.globalAlpha=t.events.length?.85:.25;c.fillRect(x,y,width,16);c.globalAlpha=1;
    c.save();c.beginPath();c.rect(Math.max(0,x+5),y,Math.max(0,Math.min(width-10,w)),17);c.clip();
    c.fillStyle=t.events.length?'#101a20':'#c0c0c8';c.fillText(`${t.name}${t.events.length?'':' — 空のパート'}`,Math.max(x+7,7),y+12);c.restore();
    c.save();c.beginPath();c.rect(Math.max(0,x+2),y+18,Math.max(0,Math.min(width-4,w)),LANE-33);c.clip();
    c.fillStyle='#10171d';
    for(const n of t.events){const nx=x+n.start*arrangeZoom,nw=Math.max(2,n.duration*arrangeZoom-1);if(nx+nw<0||nx>w)continue;const pitch=pitchMidi(n.pitch)??(36+DRUMS.indexOf(n.pitch)*4);const ny=y+21+(1-(pitch-lo)/(hi-lo))*19;c.fillRect(nx,ny,nw,2);}
    c.restore();
  }
  c.restore();
  c.fillStyle='#36363b';c.fillRect(0,0,w,TOP);c.fillStyle='#c2c2cc';c.font='10px ui-monospace, monospace';
  for(let beat=Math.floor(sx/arrangeZoom/barStep)*barStep;ARRANGE_PAD+beat*arrangeZoom-sx<w;beat+=barStep){const x=ARRANGE_PAD+beat*arrangeZoom-sx;c.fillText(String(beat/4+1),x+4,17);c.fillStyle='#777780';c.fillRect(x,21,1,7);c.fillStyle='#c2c2cc';}
  c.fillStyle='#1b1b1d';c.fillRect(0,TOP-1,w,1);
}
function updateArrangementPlayhead(){
  const x=ARRANGE_PAD+(playBeat??0)*arrangeZoom-arrangeScroller.scrollLeft;
  $('arrange-playhead').hidden=playBeat===null||x<0||x>arrangeScroller.clientWidth;
  $('arrange-playhead').style.transform=`translateX(${x}px)`;
  const beat=Math.max(0,playBeat??0),bar=Math.floor(beat/4)+1;
  $('position').firstChild.nodeValue=`${String(bar).padStart(3,'0')} `;
  $('position').querySelector('span').textContent=String(Math.floor(beat%4)+1);
}
arrange.addEventListener('click',e=>{
  const rect=arrange.getBoundingClientRect(),y=e.clientY-rect.top;if(y<TOP)return;
  const index=Math.floor((y-TOP+arrangeScroller.scrollTop)/LANE);if(index<0||index>=model.tracks.length)return;
  selectTrack(index);
  const beat=Math.max(0,(e.clientX-rect.left+arrangeScroller.scrollLeft-ARRANGE_PAD)/arrangeZoom);
  scroller.scrollLeft=Math.max(0,beat*zoom-scroller.clientWidth/3);
});
arrangeScroller.addEventListener('scroll',()=>{
  if(Math.abs($('tracks-scroll').scrollTop-arrangeScroller.scrollTop)>1)$('tracks-scroll').scrollTop=arrangeScroller.scrollTop;
  drawArrangement();updateArrangementPlayhead();
});
$('tracks-scroll').addEventListener('scroll',()=>{if(Math.abs(arrangeScroller.scrollTop-$('tracks-scroll').scrollTop)>1)arrangeScroller.scrollTop=$('tracks-scroll').scrollTop;});
new ResizeObserver(resizeArrangement).observe(arrangeScroller);
on('arrange-zoom','input',()=>{arrangeZoom=Number($('arrange-zoom').value);resizeArrangement();});
on('toggle-inspector','click',()=>{const hidden=document.body.classList.toggle('inspector-hidden');$('toggle-inspector').setAttribute('aria-pressed',String(!hidden));});
function pointer(e){const r=canvas.getBoundingClientRect();return{x:e.clientX-r.left,y:e.clientY-r.top};}
function atPointer(p){const start=Math.max(0,Math.floor((p.x-KEY+scroller.scrollLeft)/zoom/grid)*grid);const row=Math.floor((p.y-TOP+scroller.scrollTop)/ROW);return{start,pitch:rows()[row]};}
function hit(p){const pos=atPointer(p);return track().events.find(n=>rowOf(n.pitch)===rowOf(pos.pitch??'')&&p.x>=KEY+n.start*zoom-scroller.scrollLeft&&p.x<=KEY+(n.start+n.duration)*zoom-scroller.scrollLeft);}
canvas.addEventListener('pointerdown',e=>{
  if(running||pending||e.button!==0)return;
  const p=pointer(e);if(p.y<TOP)return;
  const pos=atPointer(p);if(!pos.pitch)return;
  if(p.x<KEY){audition({pitch:pos.pitch});return;}
  const found=hit(p);
  if(found){selected=found.id;gesture={before:structuredClone(model),note:structuredClone(found),x:e.clientX,y:e.clientY,resize:p.x>KEY+(found.start+found.duration)*zoom-scroller.scrollLeft-9};audition(found);}
  else{
    const n={id:id(),pitch:pos.pitch,start:pos.start,duration:grid};
    if(!fits(track(),n)){message('同じパートには同時に1音を配置できます',true);return;}
    change(()=>{track().events.push(n);selected=n.id;});
    audition(n);
  }
  canvas.setPointerCapture(e.pointerId);renderNote();draw();
});
canvas.addEventListener('pointermove',e=>{
  if(!gesture)return;const n=note();if(!n)return;
  const delta=Math.round((e.clientX-gesture.x)/zoom/grid)*grid;
  const candidate={...gesture.note};
  if(gesture.resize)candidate.duration=Math.max(grid,gesture.note.duration+delta);
  else{candidate.start=Math.max(0,gesture.note.start+delta);const row=rowOf(gesture.note.pitch)+Math.round((e.clientY-gesture.y)/ROW);candidate.pitch=rows()[Math.max(0,Math.min(rows().length-1,row))];}
  if(fits(track(),candidate)){const pitchChanged=n.pitch!==candidate.pitch;Object.assign(n,candidate);if(pitchChanged)audition(n);draw();renderNote();drawArrangement();}
});
function finishGesture(cancel=false){
  if(!gesture)return;
  if(cancel)model=gesture.before;
  else if(JSON.stringify(model)!==JSON.stringify(gesture.before)){undo.push(gesture.before);if(undo.length>60)undo.shift();redo=[];persist();}
  gesture=null;render();
}
canvas.addEventListener('pointerup',()=>finishGesture());canvas.addEventListener('pointercancel',()=>finishGesture(true));
canvas.addEventListener('contextmenu',e=>{e.preventDefault();if(running||pending)return;const found=hit(pointer(e));if(found)change(()=>{track().events=track().events.filter(n=>n.id!==found.id);selected=null;});});
scroller.addEventListener('scroll',draw);new ResizeObserver(resize).observe(scroller);

on('title','change',()=>change(()=>{model.meta.title=$('title').value;}));
on('bpm','change',()=>change(()=>{const bpm=Number($('bpm').value);if(!(bpm>0&&bpm<=1000))throw Error('BPMは1〜1000で指定してください');model.meta.bpm=bpm;const initial=model.meta.tempo_map?.find(t=>t.at===0);if(initial)initial.bpm=bpm;}));
on('track-name','change',()=>change(()=>{track().name=$('track-name').value||'Part';}));
on('device','change',()=>change(()=>{const name=$('device').value;if(model.tracks.some((t,i)=>i!==active&&t.device===name))throw Error(`${name} は別のパートが使用しています`);track().device=name;}));
on('mode','change',()=>{change(()=>{track().mode=$('mode').value;});viewStart();});
on('amp','input',()=>{$('amp-value').value=Number($('amp').value).toFixed(2);});
on('amp','change',()=>change(()=>{track().amp=Number($('amp').value);}));
on('compensation','change',()=>change(()=>{track().amp_compensation=$('compensation').checked;}));
on('grid','change',()=>{grid=Number($('grid').value);draw();});on('zoom','input',()=>{zoom=Number($('zoom').value);resize();});
on('add-track','click',()=>change(()=>{if(model.tracks.length>=64)throw Error('最大64パートです');model.tracks.push({name:`Part ${model.tracks.length+1}`,device:nextDevice(model.tracks),events:[],end:16,mode:'melody'});active=model.tracks.length-1;selected=null;}));
on('remove-track','click',()=>change(()=>{if(model.tracks.length>1){model.tracks.splice(active,1);active=0;selected=null;}}));
on('delete-note','click',()=>change(()=>{track().events=track().events.filter(n=>n.id!==selected);selected=null;}));
on('add-note','click',()=>change(()=>{
  let start=0;for(const n of [...track().events].sort((a,b)=>a.start-b.start)){if(start+grid<=n.start+1e-8)break;start=Math.max(start,n.start+n.duration);}
  const n={id:id(),start,duration:grid,pitch:track().mode==='drums'?'K':'C4'};track().events.push(n);selected=n.id;
  audition(n);
}));
for(const [element,key] of [['note-pitch','pitch'],['note-start','start'],['note-duration','duration'],['note-amp','amp']])on(element,'change',()=>change(()=>{
  const n=note();if(!n)return;const value=$(element).value;
  if(key==='amp'&&value===''){delete n.amp;return;}
  const candidate={...n,[key]:key==='pitch'?value:Number(value)};
  if(!fits(track(),candidate))throw Error('音符の位置・長さが不正か、他の音符と重なっています');
  if(key==='amp'&&!(candidate.amp>=0&&candidate.amp<=1))throw Error('強度は0〜1で指定してください');
  Object.assign(n,candidate);
  if(key==='pitch')audition(n);
}));
on('add-tempo','click',()=>change(()=>{const tempos=model.meta.tempo_map??=[];const at=tempos.length?Math.max(...tempos.map(t=>t.at))+4:4;tempos.push({at,bpm:model.meta.bpm});}));
function history(back){if(running||pending)return;const source=back?undo:redo,target=back?redo:undo;if(!source.length)return;target.push(structuredClone(model));model=source.pop();active=Math.min(active,model.tracks.length-1);selected=null;persist();render();}
on('undo','click',()=>history(true));on('redo','click',()=>history(false));
function load(song){change(()=>{model=fromSong(song);active=0;selected=null;playBeat=0;});viewStart();}
on('new','click',()=>load(blankSong()));
on('load-song','click',async()=>{if($('library').value==='')return;if(running||pending)throw Error('停止してから曲を開いてください');load(await api(`/api/song?id=${$('library').value}`));message('曲を読み込みました。旧デバイス名は自動変換済みです。');});
on('import','click',()=>{if(running||pending)throw Error('停止してから曲を開いてください');$('file').click();});
on('file','change',async()=>{const file=$('file').files[0];if(!file)return;try{if(file.size>4*1024*1024)throw Error('4MB以下のJSONを選択してください');const song=await api('/api/normalize',JSON.parse(await file.text()));load(song);message('JSONを読み込みました');}finally{$('file').value='';}});
on('export','click',async()=>{
  const song=await api('/api/normalize',toSong(model));const blob=new Blob([JSON.stringify(song,null,2)+'\n'],{type:'application/json'});
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=(song.title||'song').replace(/[\\/:*?"<>|]/g,'_')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);message('JSONを書き出しました。外部SEQなしで再利用できます。');
});
on('scan','click',async()=>{
  $('device-list').textContent='接続を確認しています…';
  try{knownDevices=await api('/api/devices');$('device-list').replaceChildren(...knownDevices.map((d,i)=>{const el=document.createElement('span');el.className='device-chip';el.textContent=d.name;el.title=d.product;el.style.setProperty('--device-color',trackColor({device:d.name},i));return el;}));if(!knownDevices.length)$('device-list').textContent='対応コントローラーは未接続です。';render();}
  catch(error){$('device-list').textContent=error.message;throw error;}
});

function setClock(seconds,state){
  const mins=Math.floor(seconds/60),secs=Math.floor(seconds%60),cent=Math.floor((seconds%1)*100);
  $('clock').textContent=`${String(mins).padStart(2,'0')}:${String(secs).padStart(2,'0')}.${String(cent).padStart(2,'0')}`;$('transport-state').textContent=state;
}
function clearVoices(){
  for(const oscillator of oscillators){try{oscillator.stop();}catch{}}oscillators.clear();
}
function clearAudition(){++auditionRevision;clearTimeout(auditionTimer);auditioner?.stop();}
function stopPreview(){
  clearInterval(previewTimer);previewTimer=null;previewing=false;clearVoices();clearAudition();
  if(audio)audio.suspend().catch(()=>{});
}
function transportSeconds(){
  if(previewing&&audio)return Math.max(0,Math.min(score.duration,audio.currentTime-previewStart));
  if(running&&hardwareClock.state==='playing')return Math.min(hardwareClock.duration,hardwareClock.elapsed+(performance.now()-hardwareClock.at)/1000);
  return beatsToSeconds(playBeat,playbackMeta??model.meta);
}
function setCursor(beat,state='STOPPED'){
  playBeat=Math.max(0,Math.min(songEndBeat(model),beat));
  setClock(beatsToSeconds(playBeat,model.meta),state);draw();updateArrangementPlayhead();
}
function finish(){stopPreview();running=false;pending=false;cancelAnimationFrame(frame);frame=null;render();}
async function stop(){
  ++transportRevision;
  if(running&&!seekDrag)playBeat=secondsToBeats(transportSeconds(),playbackMeta??model.meta);
  pending=true;stopPreview();
  try{await api('/api/stop',{});message('停止しました。選択位置から再生できます。');}finally{finish();}
}
on('stop','click',stop);
function animate(){
  if(!running)return;
  if(!seekDrag&&!seeking&&!pending){
    const elapsed=transportSeconds();
    setClock(elapsed,previewing?'PC PREVIEW':hardwareClock.state.toUpperCase());
    playBeat=secondsToBeats(elapsed,playbackMeta??model.meta);
    if(previewing&&elapsed>=score.duration){finish();return;}
  }
  draw();updateArrangementPlayhead();frame=requestAnimationFrame(animate);
}
function scheduleAudio(){
  const now=audio.currentTime,elapsed=now-previewStart;
  score.timelines.forEach((timeline,t)=>{
    while(previewIndexes[t]<timeline.events.length&&timeline.events[previewIndexes[t]].start<elapsed+.15){
      const e=timeline.events[previewIndexes[t]++];if(e.end<=elapsed||e.amp<=0)continue;
      const start=Math.max(now+.003,previewStart+e.start),end=previewStart+e.end;if(end<=start)continue;
      const oscillator=audio.createOscillator(),gain=audio.createGain();oscillator.type='triangle';oscillator.frequency.value=e.hz;
      const attack=Math.min(.006,(end-start)/3),release=Math.min(.012,(end-start)/3),level=Math.min(e.amp,.35)*.25/Math.sqrt(score.timelines.length);
      gain.gain.setValueAtTime(0,start);gain.gain.linearRampToValueAtTime(level,start+attack);gain.gain.setValueAtTime(level,end-release);gain.gain.linearRampToValueAtTime(0,end);
      oscillator.connect(gain);gain.connect(previewOutput.node);oscillators.add(oscillator);oscillator.onended=()=>{oscillators.delete(oscillator);oscillator.disconnect();gain.disconnect();};oscillator.start(start);oscillator.stop(end+.005);
    }
  });
}
function restartPreviewAt(seconds){
  clearInterval(previewTimer);clearVoices();
  if(seconds>=score.duration){playBeat=secondsToBeats(score.duration,playbackMeta);finish();return;}
  previewIndexes=score.timelines.map(t=>eventIndexAt(t.events,seconds));
  previewStart=audio.currentTime+.04-seconds;previewing=true;running=true;pending=false;
  scheduleAudio();previewTimer=setInterval(scheduleAudio,25);
}
async function commitSeek(beat){
  if(pending||seeking)return;
  ++transportRevision;
  setCursor(beat,running?'SEEK':'STOPPED');
  if(!running)return;
  const seconds=beatsToSeconds(playBeat,playbackMeta??model.meta);
  if(previewing){restartPreviewAt(Math.min(seconds,score.duration));return;}
  seeking=true;
  try{
    await api('/api/seek',{seconds:Math.min(seconds,hardwareClock.duration)});
    hardwareClock={...hardwareClock,elapsed:seconds,at:performance.now()};
  }catch(e){finish();message(e.message,true);}
  finally{seeking=false;}
}
on('rewind','click',()=>commitSeek(0));
for(const [element,scroll,padding,scale] of [[canvas,scroller,KEY,()=>zoom],[arrange,arrangeScroller,ARRANGE_PAD,()=>arrangeZoom]]){
  let previous=0;
  element.tabIndex=0;
  element.setAttribute('aria-label','小節目盛りをクリックまたはドラッグして再生位置を変更');
  const inRuler=e=>{const r=element.getBoundingClientRect();return e.clientY>=r.top&&e.clientY<r.top+TOP&&e.clientX>=r.left+padding;};
  element.addEventListener('pointermove',e=>{element.style.cursor=(seekDrag||inRuler(e))?'ew-resize':'';});
  installRulerDrag(element,{
    hit:inRuler,
    value(e){const raw=(e.clientX-element.getBoundingClientRect().left-padding+scroll.scrollLeft)/scale();return Math.max(0,Math.min(songEndBeat(model),e.shiftKey?raw:Math.round(raw/grid)*grid));},
    start(){if(pending||seeking||seekDrag||gesture)return false;previous=playBeat;seekDrag=true;++transportRevision;element.focus({preventScroll:true});},
    move(beat){setCursor(beat,'SEEK');},
    end(beat){seekDrag=false;commitSeek(beat).catch(e=>message(e.message,true));},
    cancel(){seekDrag=false;setCursor(previous,running?'PLAYING':'STOPPED');},
  });
}
on('preview','click',async()=>{
  if(running||pending||seekDrag||seeking)return;
  const revision=++transportRevision;pending=true;clearAudition();render();
  try{
    await ensureAudio();
    if(revision!==transportRevision)return;
    score=await api('/api/compile',toSong(model));
    if(revision!==transportRevision)return;
    playbackMeta=structuredClone(model.meta);
    let seconds=beatsToSeconds(playBeat,playbackMeta);if(seconds>=score.duration){seconds=0;playBeat=0;}
    restartPreviewAt(seconds);render();if(running)animate();
    message('選択位置からPCで試聴しています。');
  }catch(error){if(revision===transportRevision)finish();throw error;}
});
on('play','click',async()=>{
  if(running||pending||seekDrag||seeking)return;
  const revision=++transportRevision;pending=true;clearAudition();
  if(playBeat>=songEndBeat(model))playBeat=0;
  const seconds=beatsToSeconds(playBeat,model.meta);render();
  try{
    const status=await api('/api/play',{...toSong(model),start_seconds:seconds});
    if(revision!==transportRevision)return;
    playbackMeta=structuredClone(model.meta);hardwareClock={...status,elapsed:seconds,at:performance.now()};
    running=true;pending=false;render();setClock(seconds,'PREPARING');animate();message('選択位置からコントローラーの演奏を準備しています…');
  }catch(error){if(revision===transportRevision){pending=false;render();}throw error;}
});
let lastError=null,polling=false;
setInterval(async()=>{
  if(polling||previewing||pending||seekDrag||seeking)return;polling=true;const revision=transportRevision;
  try{const status=await api('/api/status');
    if(revision!==transportRevision||previewing||pending||seekDrag||seeking)return;
    hardwareClock={...status,at:performance.now()};
    if(status.state==='playing'||status.state==='preparing'){
      if(!running){running=true;playbackMeta=structuredClone(model.meta);render();animate();}
      setClock(status.elapsed,status.state.toUpperCase());playBeat=secondsToBeats(status.elapsed,playbackMeta);
    }else if(running){playBeat=secondsToBeats(status.elapsed,playbackMeta??model.meta);finish();}
    if(status.error&&status.error!==lastError){message(status.error,true);lastError=status.error;}
    if(!status.error)lastError=null;
  }catch(error){if(revision!==transportRevision||previewing||pending)return;if(running)finish();message('Rustバックエンドに接続できません。起動状態を確認してください。',true);}
  finally{polling=false;}
},500);
document.addEventListener('keydown',e=>{
  if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName))return;
  if(e.code==='Space'){e.preventDefault();$(running?'stop':'preview').click();}
  if(e.code==='Delete'||e.code==='Backspace'){e.preventDefault();if(selected&&!running)$('delete-note').click();}
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();history(!e.shiftKey);}
});
window.addEventListener('pagehide',()=>{stopPreview();if(running)fetch('/api/stop',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}',keepalive:true}).catch(()=>{});});
async function init(){
  let saved=null;try{saved=localStorage.getItem(STORE);}catch{message('自動保存は利用できません。JSONで保存してください。',true);}
  if(saved){try{model=fromSong(await api('/api/normalize',JSON.parse(saved)));}catch(e){message(`自動保存を復元できません: ${e.message}`,true);}}
  render();viewStart();
  try{const songs=await api('/api/songs');options($('library'),[['','曲を選択…'],...songs.map(s=>[String(s.id),s.name])],'');}catch(e){message(e.message,true);}
}
init().catch(e=>message(e.message,true));
