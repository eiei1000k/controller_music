import test from 'node:test';
import assert from 'node:assert/strict';
import {fromSong,toSong,fits,blankSong,secondsToBeats,nextDevice,pitchMidi,beatsToSeconds,eventIndexAt,songEndBeat} from '../studio/model.js';

test('round trip preserves rests, trailing silence, per-note overrides and tempo changes',()=>{
  const song=blankSong();song.tempo_map=[{at:2,bpm:90}];
  song.tracks[0].notes=[{note:'R',length:2},{note:'Db4',length:3,amp:.22,amp_compensation:false},{note:'R',length:7}];
  const result=toSong(fromSong(song));assert.deepEqual(result,song);
});
test('editing inserts rests and exports original division',()=>{
  const model=fromSong(blankSong());model.tracks[0].end=0;
  model.tracks[0].events=[{id:'x',pitch:'C4',start:1,duration:.5}];
  assert.deepEqual(toSong(model).tracks[0].notes,[{note:'R',length:4},{note:'C4',length:2}]);
});
test('overlap rejection allows adjacent notes and movement of the selected note',()=>{
  const track={events:[{id:'a',start:0,duration:1}]};
  assert.equal(fits(track,{id:'b',start:1,duration:.25}),true);
  assert.equal(fits(track,{id:'b',start:.75,duration:.25}),false);
  assert.equal(fits(track,{id:'a',start:0,duration:2}),true);
  const model=fromSong(blankSong());model.tracks[0].events=[{id:'a',pitch:'C4',start:0,duration:2},{id:'b',pitch:'D4',start:1,duration:1}];
  assert.throws(()=>toSong(model),/重なって/);
});
test('negative, zero and nonfinite note timing is rejected',()=>{
  const track={events:[]};
  for(const n of [{start:-1,duration:1},{start:0,duration:0},{start:NaN,duration:1},{start:0,duration:Infinity}])assert.equal(fits(track,n),false);
});
test('tempo-aware playhead crosses a change',()=>{
  assert.equal(secondsToBeats(2,{bpm:120,tempo_map:[{at:2,bpm:60}]}),3);
});
test('device allocation and enharmonic notation',()=>{
  assert.equal(nextDevice([{device:'L1'},{device:'R1'}]),'P1');
  assert.equal(pitchMidi('Db4'),pitchMidi('C#4'));
});
test('empty tracks remain exportable by the legacy Python engine',()=>{
  const model=fromSong(blankSong());model.tracks[0].end=0;model.tracks[0].events=[];
  assert.deepEqual(toSong(model).tracks[0].notes,[{note:'R',length:16}]);
});
test('seeking converts beats and seconds across multiple tempo changes',()=>{
  const meta={bpm:120,tempo_map:[{at:2,bpm:60},{at:6,bpm:180}]};
  for(const beat of [0,1,2,3.5,6,8,24])assert.ok(Math.abs(secondsToBeats(beatsToSeconds(beat,meta),meta)-beat)<1e-9);
  assert.equal(beatsToSeconds(4,meta),3);
});
test('seek retains a sustained note and skips completed notes and rests',()=>{
  const events=[{start:0,end:1},{start:2,end:5},{start:6,end:7}];
  assert.equal(eventIndexAt(events,0),0);
  assert.equal(eventIndexAt(events,1.5),1);
  assert.equal(eventIndexAt(events,3),1);
  assert.equal(eventIndexAt(events,5),2);
  assert.equal(eventIndexAt(events,8),3);
  assert.equal(eventIndexAt([],1),0);
});
test('seek limit includes trailing rests and newly extended notes',()=>{
  const model=fromSong(blankSong());assert.equal(songEndBeat(model),16);
  model.tracks[0].events.push({start:20,duration:2});assert.equal(songEndBeat(model),22);
});
