export const COLORS = ['#b9f67b','#77cdd2','#e3b97c','#c6a0e9','#ed9f9f','#82b8ee','#dfd37d'];
const NAMES = ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B'];
export const DRUMS = ['H','S','T','K'];
let serial = 0;
export function id() { return `n${++serial}`; }
export function midiName(midi) { return NAMES[((midi % 12)+12)%12] + (Math.floor(midi/12)-1); }
export function pitchMidi(pitch) {
  const match = /^([A-G])([#bB]?)(-?\d+)$/i.exec(pitch);
  if (!match) return null;
  const base = {C:0,D:2,E:4,F:5,G:7,A:9,B:11}[match[1].toUpperCase()];
  return (Number(match[3])+1)*12+base+(match[2]==='#'?1:match[2]?-1:0);
}
export function fromSong(song) {
  const {tracks, assignment, ...meta} = structuredClone(song);
  return {meta,tracks:tracks.map(track=>{
    const {notes,sequence,sequence_file,...settings}=track;
    let cursor=0;const events=[];
    for (const note of notes ?? []) {
      const duration=note.length*4/song.division;
      if (!['R','REST'].includes(note.note.toUpperCase())) {
        const {note:pitch,length,...extra}=note;
        events.push({id:id(),pitch,start:cursor,duration,...extra});
      }
      cursor+=duration;
    }
    return {...settings,events,end:cursor,mode:events.some(e=>DRUMS.includes(e.pitch.toUpperCase()))?'drums':'melody'};
  })};
}
export function toSong(model) {
  const song=structuredClone(model.meta);
  song.tracks=model.tracks.map(track=>{
    const {events,end,mode,...settings}=track;
    const notes=[];let cursor=0;
    for(const event of [...events].sort((a,b)=>a.start-b.start)) {
      if(!Number.isFinite(event.start)||event.start<0||!Number.isFinite(event.duration)||event.duration<=0) throw Error('音符の位置・長さが不正です');
      if(event.start<cursor-1e-8) throw Error(`${track.name}: 同じパートの音符が重なっています`);
      if(event.start>cursor+1e-8) notes.push({note:'R',length:(event.start-cursor)*song.division/4});
      const {id,pitch,start,duration,...extra}=event;
      notes.push({note:pitch,length:duration*song.division/4,...extra});
      cursor=event.start+event.duration;
    }
    const tail=Math.max(end ?? 0,cursor,notes.length?0:4);
    if(tail>cursor+1e-8) notes.push({note:'R',length:(tail-cursor)*song.division/4});
    return {...settings,notes};
  });
  return song;
}
export function fits(track,event) {
  return Number.isFinite(event.start)&&event.start>=0&&Number.isFinite(event.duration)&&event.duration>0&&
    track.events.every(n=>n.id===event.id||n.start+n.duration<=event.start+1e-8||event.start+event.duration<=n.start+1e-8);
}
export function blankSong() {
  return {title:'Untitled session',bpm:120,division:16,default_amp:0.18,amp_compensation:true,
    tracks:[{name:'Melody',device:'L1',notes:[{note:'R',length:64}]},{name:'Harmony',device:'R1',notes:[{note:'R',length:64}]}]};
}
export function nextDevice(tracks) {
  for(let i=1;i<=64;i++) for(const side of ['L','R','P']) {
    const name=side+i;if(!tracks.some(t=>t.device===name)) return name;
  }
}
export function secondsToBeats(seconds,meta) {
  const tempos=[...(meta.tempo_map ?? [])].sort((a,b)=>a.at-b.at);
  if(!tempos.length||tempos[0].at>0)tempos.unshift({at:0,bpm:meta.bpm});
  let remaining=seconds;
  for(let i=0;i<tempos.length;i++) {
    const t=tempos[i],next=tempos[i+1];
    const span=next?(next.at-t.at)*60/t.bpm:Infinity;
    if(remaining<span)return t.at+remaining*t.bpm/60;
    remaining-=span;
  }
  return 0;
}
