import test from 'node:test';
import assert from 'node:assert/strict';
import {DEFAULT_CONTROLS, normalizeControls, splitBounds, splitPixels, createPreviewOutput, setupControls, createNoteAuditioner, installRulerDrag} from '../studio/controls.js';

test('restores panel ratios and mute without accepting invalid stored values', () => {
  const saved = {inspector: .3, tracks: .4, notes: .15, arrangement: .65, volume: 0};
  assert.deepEqual(normalizeControls(JSON.parse(JSON.stringify(saved))), saved);
  assert.deepEqual(normalizeControls(null), DEFAULT_CONTROLS);
  const invalid = normalizeControls({inspector: '0.3', tracks: Infinity, notes: -1, arrangement: 5, volume: NaN});
  assert.equal(invalid.inspector, DEFAULT_CONTROLS.inspector);
  assert.equal(invalid.tracks, DEFAULT_CONTROLS.tracks);
  assert.equal(invalid.notes, 0);
  assert.equal(invalid.arrangement, 1);
  assert.equal(invalid.volume, 1);
});

test('restoring a wide layout on a smaller window keeps the editor visible', () => {
  for (const kind of ['inspector', 'tracks', 'notes']) {
    for (const width of [300, 500, 800, 1400]) {
      const {min, max} = splitBounds(kind, width);
      const pixels = splitPixels(kind, .95, width);
      assert.ok(pixels >= min && pixels <= max);
      assert.ok(width - pixels >= Math.min(width, kind === 'inspector' ? 420 : 220));
    }
  }
});

test('vertical split retains minimum track and piano roll heights', () => {
  assert.equal(splitPixels('arrangement', 0, 600), 150);
  assert.equal(splitPixels('arrangement', 1, 600), 370);
  assert.equal(splitPixels('arrangement', .5, 600), 300);
  assert.equal(splitPixels('arrangement', .5, 800), 400);
});

test('preview volume uses a single shared output with a ramp to exact silence', () => {
  const calls = [], destination = {}, connections = [];
  let creations = 0;
  const gain = {value: 1, cancelScheduledValues: t => calls.push(['cancel',t]),
    setValueAtTime: (v,t) => calls.push(['start',v,t]),
    linearRampToValueAtTime: (v,t) => calls.push(['ramp',v,t])};
  const node = {gain, connect: target => connections.push(target)};
  const audio = {currentTime: 2, destination, createGain() {creations++; return node;}};
  const output = createPreviewOutput(audio, .4);
  assert.equal(output.node, node);
  assert.equal(gain.value, .4);
  assert.deepEqual(connections, [destination]);
  output.setVolume(0);
  assert.deepEqual(calls.at(-1), ['ramp',0,2.02]);
  audio.currentTime = 3;
  output.setVolume(.8);
  assert.deepEqual(calls.at(-1), ['ramp',.8,3.02]);
  assert.equal(creations, 1);
});

test('drag commits a ratio, Escape restores it, and volume updates without a song edit', () => {
  // Exercise the real pointer handlers without requiring a browser or audio hardware.
  const originals = new Map();
  const install = (name, value) => { originals.set(name, Object.getOwnPropertyDescriptor(globalThis, name)); Object.defineProperty(globalThis, name, {value, configurable: true}); };
  const styles = () => { const values = new Map(); return {setProperty:(k,v)=>values.set(k,v),removeProperty:k=>values.delete(k),getPropertyValue:k=>values.get(k)}; };
  class Element extends EventTarget {
    constructor() { super(); this.style=styles(); this.attrs={}; this.clientWidth=1000; this.clientHeight=600; this.offsetHeight=40; this.value=''; this.classes=new Set(); this.classList={add:x=>this.classes.add(x),remove:x=>this.classes.delete(x)}; }
    setAttribute(k,v) { this.attrs[k]=v; }
    focus() {}
    setPointerCapture(id) { this.captured=id; }
    hasPointerCapture(id) { return this.captured===id; }
    releasePointerCapture() { this.captured=null; this.dispatchEvent(new Event('lostpointercapture')); }
  }
  const elements=new Map(), root=new Element(), body=new Element(), doc=new EventTarget(), win=new EventTarget(), saved=new Map(), frames=new Map();
  const get=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
  doc.getElementById=get;doc.documentElement=root;doc.body=body;
  get('studio-layout').clientWidth=1200;
  get('workspace').querySelector=()=>get('tempo');
  for(const [id,key,axis] of [['inspector-panel','--inspector-width','width'],['track-panel','--track-width','width'],['note-panel','--note-width','width'],['arrangement-panel','--arrangement-height','height']])get(id).getBoundingClientRect=()=>({[axis]:parseFloat(root.style.getPropertyValue(key))});
  const dispatch=(target,type,props={})=>{const e=new Event(type,{cancelable:true});Object.assign(e,{button:0,isPrimary:true,pointerId:1,clientX:100,clientY:100,...props});target.dispatchEvent(e);};
  let counter=0;
  try {
    install('document',doc);install('window',win);
    install('localStorage',{getItem:k=>saved.get(k)??null,setItem:(k,v)=>saved.set(k,v)});
    install('ResizeObserver',class {observe(){}});
    install('requestAnimationFrame',callback=>{frames.set(++counter,callback);return counter;});
    install('cancelAnimationFrame',id=>frames.delete(id));
    const volumes=[];
    setupControls({onVolume:v=>volumes.push(v)});
    const handle=get('inspector-splitter'), initial=parseFloat(root.style.getPropertyValue('--inspector-width'));
    dispatch(handle,'pointerdown');dispatch(handle,'pointermove',{clientX:200});dispatch(handle,'pointerup',{clientX:200});
    assert.equal(parseFloat(root.style.getPropertyValue('--inspector-width')),initial+100);
    const committed=saved.get('controller-music-controls-v1');
    assert.equal(JSON.parse(committed).inspector,(initial+100)/1194);
    assert.equal(body.classes.has('resizing-panels'),false);
    dispatch(handle,'pointerdown');dispatch(handle,'pointermove',{clientX:250});dispatch(doc,'keydown',{key:'Escape'});
    assert.equal(parseFloat(root.style.getPropertyValue('--inspector-width')),initial+100);
    assert.equal(saved.get('controller-music-controls-v1'),committed);
    get('preview-volume').value='0';dispatch(get('preview-volume'),'input');dispatch(get('preview-volume'),'change');
    assert.equal(volumes.at(-1),0);
    assert.equal(get('preview-volume-value').value,'ミュート');
    assert.equal(JSON.parse(saved.get('controller-music-controls-v1')).volume,0);
    assert.deepEqual([...saved.keys()],['controller-music-controls-v1']);
  } finally {
    for(const [name,descriptor] of originals){if(descriptor)Object.defineProperty(globalThis,name,descriptor);else delete globalThis[name];}
  }
});

test('note audition uses the selected pitch and preview output, releasing the previous voice',()=>{
  const oscillators=[],gains=[],output={};
  const audio={currentTime:1,createOscillator(){
    const oscillator={frequency:{value:0},stops:[],connect(target){this.target=target;},disconnect(){this.disconnected=true;},start(t){this.started=t;},stop(t){this.stops.push(t);}};
    oscillators.push(oscillator);return oscillator;
  },createGain(){const node={gain:{value:.04,setValueAtTime(){},linearRampToValueAtTime(){},cancelScheduledValues(){}},connect(target){this.target=target;},disconnect(){this.disconnected=true;}};gains.push(node);return node;}};
  const audition=createNoteAuditioner(audio,output);
  audition.play(440,.04);
  assert.equal(oscillators[0].frequency.value,440);
  assert.equal(gains[0].target,output);
  assert.equal(oscillators[0].stops[0],1.21);
  audio.currentTime=1.05;audition.play(523.25,.05);
  assert.equal(oscillators[1].frequency.value,523.25);
  assert.equal(oscillators[0].stops.at(-1),1.065);
  oscillators[0].onended();assert.equal(gains[0].disconnected,true);
  audition.stop();assert.equal(oscillators[1].stops.at(-1),1.065);
  audition.play(0);assert.equal(oscillators.length,2);
});

test('ruler drag previews a position and commits once; cancellation does not seek',()=>{
  class Canvas extends EventTarget {
    setPointerCapture(id){this.pointer=id;}
    hasPointerCapture(id){return this.pointer===id;}
    releasePointerCapture(){this.pointer=null;this.dispatchEvent(new Event('lostpointercapture'));}
  }
  const canvas=new Canvas(),moves=[],ends=[];let starts=0,cancels=0;
  installRulerDrag(canvas,{hit:e=>e.clientY<28,value:e=>e.clientX/10,start:()=>{starts++;},move:v=>moves.push(v),end:v=>ends.push(v),cancel:()=>cancels++});
  function fire(type,x,y=10){const e=new Event(type,{cancelable:true});Object.assign(e,{pointerId:1,button:0,clientX:x,clientY:y});canvas.dispatchEvent(e);}
  fire('pointerdown',10,50);assert.equal(starts,0);
  fire('pointerdown',10);fire('pointermove',50,70);fire('pointerup',80,70);
  assert.deepEqual(moves,[1,5]);assert.deepEqual(ends,[8]);assert.equal(cancels,0);
  fire('pointerdown',20);fire('pointercancel',20);assert.equal(cancels,1);assert.equal(ends.length,1);
});
