// 96 BPM, four beats per bar. Render only the current bar and its neighbours.
// All instruments are synthesized locally. The score and WAV use the same mix.
function createYearbookScore(ctx, stats, scenes) {
  const rate = 22050, beat = .625, bar = beat * 4, size = bar * rate;
  const end = scenes[scenes.length - 1];
  const length = Math.round((end.start + end.duration) / bar);
  const bars = Array.from({length}, () => []);
  const first = stats.days.findIndex(v => v > 0);
  const days = stats.days.slice(first, stats.days.length - [...stats.days].reverse().findIndex(v => v > 0));
  const peak = Math.max(1, ...days);
  // Seed the groove with the shape of this year's activity, never a name or identifier.
  const seed = days.reduce((a, b) => Math.imul(a ^ b, 16777619), 2166136261);
  let state = seed;
  function rand() {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  }
  const keys = {
    D:[38,54,57,61,64], Bm:[35,54,57,61,62], G:[31,54,57,59,62], A:[33,55,57,61,64],
    Fm:[30,52,57,61,66], Em:[40,55,59,62,66], Gm:[31,55,58,62,64], D6:[38,54,57,59,62]
  };
  // Each row pairs a chord with a melody. Space between phrases lets the story breathe.
  const parts = [
    [['D',74,78,76,69], ['Bm',71,73,74,66,69], ['G',71,69,66,62], ['A',64,66,69,73]],
    [['G',74,76,78,76,71], ['A',73,71,69,64], ['Fm',69,73,76,73], ['Bm',71,66,69]],
    [['Em',67,71,74,71], ['Gm',70,69,67,64], ['D6',66,64,62], ['A',64,69,71,73]],
    [['Bm',66,69,74], ['Fm',73,76,73], ['G',71,74,69], ['A',69,67,64,69]]
  ];
  const rhythms = {2:[0,2], 3:[0,1.5,2.5], 4:[0,1,1.5,2.75], 5:[0,.75,1.5,2.5,3.5]};
  const release = {piano:.34, guitar:.25, keys:.2, bass:.065, dot:.085};
  const dataBars = Math.max(1, length - Math.min(3, Math.floor(length / 4)));
  let scene = 0;
  for (let i = 0; i < length; i++) {
    while (scene + 1 < scenes.length && scenes[scene + 1].start <= i * bar) scene++;
    const mood = scenes[scene].mood;
    const intro = i === 0 || mood === 'open';
    const last = i === length - 1, reprise = i === length - 2 && i > 0;
    const calm = mood === 'quiet' || intro || mood === 'close' || last || reprise;
    const strong = !calm && mood === 'lift';
    const phrase = Math.floor(i / 4);
    const section = phrase === 0 ? 0 : [0,1,2,3,1,0,2,3][phrase % 8];
    let line = parts[section][i % 4];
    if (intro) line = parts[0][i % 4];
    if (reprise) line = parts[0][0];
    if (last) line = ['D6', 66, 62];
    const [name,...notes] = line, [root,...chord] = keys[name];
    // A note can sustain into the next bar. Preserve the tail when seeking.
    function add(kind, key, at, duration, gain, pan = 0, delay = 0) {
      const time = at * beat + delay + .012 + (rand() - .5) * .012;
      bars[i].push({kind, key, start:Math.round(time * rate), hold:duration * beat,
        gain:gain * (.94 + rand() * .12), pan});
    }
    const guitar = reprise || (!last && !intro && !strong && phrase % 3 === 2);
    const times = rhythms[notes.length];
    for (let j = 0; j < notes.length; j++) {
      if (calm && !intro && !reprise && !last && j === 1 && notes.length > 3) continue;
      const d = (times[j+1] ?? 4) - times[j];
      add(guitar ? 'guitar' : 'piano', notes[j], times[j], d * (last ? .96 : .79),
        (guitar ? .093 : .084) * (j === 0 ? 1 : .87) * (calm && !intro && !reprise ? .84 : 1),
        guitar ? .23 : -.10, times[j] % 1 === .5 ? .016 : 0);
    }
    if (last) add('piano', 74, 2, 1.8, .058, .12);
    if (calm) add('piano', root+12, 0, 3, .044, -.24);
    const comp = calm ? [[0,3.6,1]] : strong ? [[0,1.2,1],[1.54,.39,.62],[2.53,.77,.78],[3.5,.3,.51]]
                                             : [[0,1.8,1],[2.51,1,.71]];
    for (const [at,d,amp] of comp) chord.forEach((n,j) =>
      add('keys', n, at, d, .03 * amp, (j - 1.5) * .21, (calm ? .038 : .009) * j));
    if (i > 0) {
      const bass = calm ? [[0,0,3.1]] : strong && i % 2 === 0 ?
        [[0,0,1.12],[1.53,7,.48],[2.26,12,.18],[2.55,12,.48],[3.52,7,.39]] :
        [[0,0,1.37],[1.55,7,.49],[2.5,0,1.12]];
      for (const [t,delta,d] of bass) add('bass',root+delta,t,d,(calm ? .055 : .083) * (t ? .82 : 1));
    }
    if (!calm) {
      const kicks = strong ? [[0,1.54,2.53],[0,1.78,2.51,3.56],[0,.77,2,2.52],[0,1.55,2.26]][i%4]
                           : i % 2 ? [0,1.55,2.5] : [0,2.5];
      kicks.forEach((t,j) => add('kick',0,t,.75,(strong ? .176 : .15) * (j ? .83 : 1)));
      for (const t of [1,3]) add(strong ? 'snare':'rim',0,t,.5,strong ? .103 : .065,.06,.017);
      for (let j = 0; j < 8; j++) {
        if (i % 4 === 3 && j === 7) continue;
        add('hat',0,j/2,.15,(strong ? .033 : .025)*[1,.69,.85,.58][j%4],-.26,j%2 ? .018 : 0);
        if (strong && j % 2) add('hat',0,j/2+.26,.15,.013,.36);
      }
      if (i % 4 === 3 && strong) for (let j=1; j<=3; j++) add('snare',0,3+j*.25,.25,.018+j*.01,.18);
      if (strong) for (const t of [.55,1.59,2.53,3.54]) chord.slice(1).forEach((n,j) =>
        add('guitar',n+12,t,.12,.013,.46,j*.012));
    }
    // One chronological slot per day. Fit sparse and dense histories to the same groove.
    if (i < dataBars) {
      const a = Math.round(i * days.length / dataBars), b = Math.round((i+1) * days.length / dataBars);
      const pitches = chord.concat(chord.map(n => n+12)).sort((x,y) => x-y);
      const slots = Math.max(8, Math.ceil((b-a)/8)*8);
      for (let k=a; k<b; k++) {
        if (!days[k]) continue;
        const tick = Math.floor((k-a)*slots/(b-a));
        const key = pitches[Math.round(Math.sqrt(days[k]/peak)*(pitches.length-1))];
        add('dot',key,tick*4/slots,Math.min(.36,6/slots),.015*Math.sqrt(8/slots),
          -.34 + .13*Math.sin(i*.77),tick % 2 ? .016 : 0);
      }
    }
  }

  // Synthesize a few short, pitched samples once. Fractional playback covers nearby keys.
  const samples = new Map(), tau = Math.PI * 2, {sin,exp} = Math;
  function sample(kind, key) {
    const id = kind + key;
    if (samples.has(id)) return samples.get(id);
    const seconds = {hat:.15,kick:.5,rim:.25,snare:.32,dot:.4}[kind] || 2.94;
    const data = new Float32Array(Math.ceil(rate * seconds));
    const freq = 440 * 2 ** ((key-69)/12), attack = kind === 'keys' ? .007 : .002;
    let noise = 87523, prev = 0;
    for (let j=0;j<data.length;j++) {
      const t = j/rate, p = tau*freq*t;
      noise = (Math.imul(1664525, noise) + 1013904223) >>> 0;
      const r = noise / 2147483648 - 1, air = r-prev;
      prev = r;
      let x;
      if (kind === 'piano') {
        // A detuned unison, slightly stretched upper partials and a short hammer transient.
        x = (.65*sin(p)+.35*sin(p*1.0014+.1)) * exp(-1.67*t)
          + (.52*sin(p*2.0006+.7)+.18*sin(p*3.002-.5))*exp(-3.5*t)
          + (.15*sin(p*4.006)+.09*sin(p*5.011)+.06*sin(p*7.028))*exp(-8*t)
          + .12*r*exp(-97*t);
      } else if (kind === 'keys') {
        x = (sin(p+.83*sin(2*p)*exp(-8*t))+.22*sin(p*1.001+.7)+.14*sin(2*p)*exp(-2*t))
          * exp(-1.2*t) * (.94+.05*sin(t*30));
      } else if (kind === 'guitar') {
        const q = p+.15*sin(30*t)*Math.min(t*3,1)+.19*(1-exp(-32*t));
        x = (.91*sin(q)+.63*sin(q*2+.23)*exp(-.35*t)+.18*sin(q*3+.42)*exp(-.8*t)
          -.15*sin(q*5)*exp(-1.3*t)+.12*sin(q*8)*exp(-4*t)+.08*r*exp(-62*t))*exp(-1.58*t);
      } else if (kind === 'bass') {
        const q = p+.65*(1-exp(-30*t));
        x = (sin(q)+.49*sin(q*2)*exp(-.2*t)+.24*sin(q*3)*exp(-.63*t)+.12*sin(q*4)*exp(-1.2*t))*exp(-1.27*t);
      } else if (kind === 'dot') {
        x = (sin(p)+.31*sin(2*p)*exp(-15*t)+.27*sin(2.985*p-1.8)*exp(-13*t))*exp(-9*t);
      } else if (kind === 'kick') {
        x = sin(tau*(51*t+3.22*(1-exp(-32*t))+.77*(1-exp(-115*t))))*exp(-10.6*t)+.15*r*exp(-160*t);
      } else if (kind === 'snare') {
        x = .7*sin(tau*(172*t+.6*(1-exp(-55*t))))*exp(-23*t) + (.42*air+.46*r)*exp(-16*t);
      } else if (kind === 'rim') {
        x = (sin(tau*443*t)+.6*sin(tau*823*t)+.42*r)*exp(-45*t)+.32*air*exp(-26*t);
      } else {
        x = air*(.7*exp(-46*t)+.22*exp(-30*t));
      }
      data[j] = x * Math.min(1,t/attack,(seconds-t)*30);
    }
    samples.set(id,data);
    return data;
  }

  function mix(i) {
    const left = new Float32Array(size), right = new Float32Array(size);
    for (let b=Math.max(0,i-1); b<=i; b++) for (const ev of bars[b]) {
      const {kind, key, hold, gain, pan} = ev;
      const base = Math.floor(key/5)*5, step = 2**((key-base)/12);
      const tail = release[kind] || .025;
      const count = Math.ceil((hold+tail)*rate);
      const pos = (b-i)*size + ev.start;
      if (pos+count+rate*.49<=0) continue;
      const wave = sample(kind,base);
      const n = Math.min(count,Math.floor((wave.length-1)/step));
      function layer(sec,volume,stereo) {
        const start = pos + Math.round(sec*rate), endNote = Math.min(n, size-start);
        const l = volume*Math.sqrt(1-stereo), r = volume*Math.sqrt(1+stereo);
        for (let j=Math.max(0,-start); j<endNote; j++) {
          const p = j*step, k = p|0;
          const s = (wave[k]+(p-k)*(wave[k+1]-wave[k])) * Math.min(1,(n-j)/(rate*tail));
          left[j+start] += s*l;
          right[j+start] += s*r;
        }
      }
      layer(0,gain,pan);
      if (key && kind !== 'bass') {
        layer(.027,gain*.15,-pan-.2);
        layer(.057,gain*.1,.35-pan);
        if (kind !== 'keys') layer(beat*.75,gain*.136,-pan);
      }
    }
    for (let j=0; j<size; j++) {
      const level = 1.45 * (i === length-1 ? Math.min(1,(size-j)/(rate*1.53)) ** 2 : 1);
      left[j] = Math.tanh(level*left[j]);
      right[j] = Math.tanh(level*right[j]);
    }
    return [left,right];
  }

  let live = null;
  function stop() {
    if (!live) return;
    live.bus.gain.cancelScheduledValues(ctx.currentTime);
    live.bus.gain.setTargetAtTime(0,ctx.currentTime,.002);
    for (const src of live.nodes) src.stop(ctx.currentTime+.012);
    live = null;
  }
  function play(offsetSeconds = 0) {
    stop();
    const offset = Math.max(0,offsetSeconds);
    if (!(offset < length*bar)) return;
    const bus = ctx.createGain(), nodes = new Set();
    bus.connect(ctx.destination);
    const session = live = {bus,nodes};
    let next = Math.floor(offset/bar);
    // Build the first bar before starting the clock to preserve its piano attack
    // even on devices which take a while to synthesize the instrument bank.
    let initial = mix(next);
    const origin = ctx.currentTime - offset + .015;
    bus.gain.setValueAtTime(0,ctx.currentTime);
    bus.gain.linearRampToValueAtTime(1,ctx.currentTime+.022);
    function fill() {
      if (live !== session) return;
      next = Math.max(next, Math.floor((ctx.currentTime-origin)/bar));
      while (next < length && nodes.size < 2) {
        const i = next++, data = initial || mix(i), when = origin + i*bar;
        initial = null;
        const buffer = ctx.createBuffer(2,size,rate);
        for (let c=0; c<2; c++) buffer.getChannelData(c).set(data[c]);
        const skip = Math.max(0,offset-i*bar,ctx.currentTime-when);
        if (skip >= bar) continue;
        const src = ctx.createBufferSource();
        src.buffer = buffer;
        src.connect(bus);
        nodes.add(src);
        src.onended = () => {
          nodes.delete(src);
          src.disconnect();
          if (live === session) fill();
          else if (!nodes.size) bus.disconnect();
        };
        src.start(when+skip,skip);
      }
      if (!nodes.size) { bus.disconnect(); live = null; }
    }
    fill();
  }

  async function renderWav() {
    const header = new ArrayBuffer(44), view = new DataView(header);
    function label(at,str) { for (let j=0;j<str.length;j++) view.setUint8(at+j,str.charCodeAt(j)); }
    const bytes = size*length*4;
    label(0,'RIFF'); view.setUint32(4,36+bytes,true); label(8,'WAVEfmt ');
    view.setUint32(16,16,true); view.setUint16(20,1,true); view.setUint16(22,2,true);
    view.setUint32(24,rate,true); view.setUint32(28,rate*4,true);
    view.setUint16(32,4,true); view.setUint16(34,16,true); label(36,'data'); view.setUint32(40,bytes,true);
    const parts = [header];
    for (let i=0; i<length; i++) {
      const [left,right] = mix(i), buf = new DataView(new ArrayBuffer(size*4));
      for (let j=0;j<size;j++) {
        buf.setInt16(j*4, Math.round(left[j]*32767), true);
        buf.setInt16(j*4+2, Math.round(right[j]*32767), true);
      }
      parts.push(buf.buffer);
      if (i%4 === 3) await new Promise(resolve => setTimeout(resolve,0));
    }
    return new Blob(parts,{type:'audio/wav'});
  }
  return {play,stop,renderWav};
}
