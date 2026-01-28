// Sound definitions using Web Audio API (no external files needed)
const audioCtx = new (window.AudioContext || window.webkitAudioContext)();

const sounds = [
    { name: 'Kick',    key: 'Q', color: '#e74c3c', play: () => synthKick() },
    { name: 'Snare',   key: 'W', color: '#e67e22', play: () => synthSnare() },
    { name: 'Hi-Hat',  key: 'E', color: '#f1c40f', play: () => synthHiHat() },
    { name: 'Clap',    key: 'R', color: '#2ecc71', play: () => synthClap() },
    { name: 'Tom',     key: 'A', color: '#1abc9c', play: () => synthTom() },
    { name: 'Rim',     key: 'S', color: '#3498db', play: () => synthRim() },
    { name: 'Cowbell', key: 'D', color: '#9b59b6', play: () => synthCowbell() },
    { name: 'Bleep',   key: 'F', color: '#e84393', play: () => synthBleep() },
];

// Volume control
const volumeSlider = document.getElementById('volume');
function getGain() { return parseFloat(volumeSlider.value); }

// --- Synth functions ---

function synthKick() {
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(150, audioCtx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.5);
    gain.gain.setValueAtTime(getGain(), audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.5);
    osc.connect(gain).connect(audioCtx.destination);
    osc.start(); osc.stop(audioCtx.currentTime + 0.5);
}

function synthSnare() {
    // Noise burst + tone
    const bufferSize = audioCtx.sampleRate * 0.15;
    const buffer = audioCtx.createBuffer(1, bufferSize, audioCtx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < bufferSize; i++) data[i] = Math.random() * 2 - 1;
    const noise = audioCtx.createBufferSource();
    noise.buffer = buffer;
    const noiseGain = audioCtx.createGain();
    noiseGain.gain.setValueAtTime(getGain() * 0.8, audioCtx.currentTime);
    noiseGain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.15);
    const filter = audioCtx.createBiquadFilter();
    filter.type = 'highpass'; filter.frequency.value = 1000;
    noise.connect(filter).connect(noiseGain).connect(audioCtx.destination);
    noise.start(); noise.stop(audioCtx.currentTime + 0.15);

    const osc = audioCtx.createOscillator();
    const oscGain = audioCtx.createGain();
    osc.type = 'triangle'; osc.frequency.value = 180;
    oscGain.gain.setValueAtTime(getGain() * 0.5, audioCtx.currentTime);
    oscGain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.1);
    osc.connect(oscGain).connect(audioCtx.destination);
    osc.start(); osc.stop(audioCtx.currentTime + 0.1);
}

function synthHiHat() {
    const bufferSize = audioCtx.sampleRate * 0.08;
    const buffer = audioCtx.createBuffer(1, bufferSize, audioCtx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < bufferSize; i++) data[i] = Math.random() * 2 - 1;
    const src = audioCtx.createBufferSource();
    src.buffer = buffer;
    const gain = audioCtx.createGain();
    gain.gain.setValueAtTime(getGain() * 0.4, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.08);
    const hp = audioCtx.createBiquadFilter();
    hp.type = 'highpass'; hp.frequency.value = 5000;
    src.connect(hp).connect(gain).connect(audioCtx.destination);
    src.start(); src.stop(audioCtx.currentTime + 0.08);
}

function synthClap() {
    for (let i = 0; i < 3; i++) {
        setTimeout(() => {
            const bufSize = audioCtx.sampleRate * 0.02;
            const buf = audioCtx.createBuffer(1, bufSize, audioCtx.sampleRate);
            const d = buf.getChannelData(0);
            for (let j = 0; j < bufSize; j++) d[j] = Math.random() * 2 - 1;
            const s = audioCtx.createBufferSource(); s.buffer = buf;
            const g = audioCtx.createGain();
            g.gain.setValueAtTime(getGain() * 0.6, audioCtx.currentTime);
            g.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.1);
            const bp = audioCtx.createBiquadFilter();
            bp.type = 'bandpass'; bp.frequency.value = 2500;
            s.connect(bp).connect(g).connect(audioCtx.destination);
            s.start(); s.stop(audioCtx.currentTime + 0.1);
        }, i * 15);
    }
}

function synthTom() {
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(200, audioCtx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(50, audioCtx.currentTime + 0.3);
    gain.gain.setValueAtTime(getGain(), audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.3);
    osc.connect(gain).connect(audioCtx.destination);
    osc.start(); osc.stop(audioCtx.currentTime + 0.3);
}

function synthRim() {
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = 'square';
    osc.frequency.value = 800;
    gain.gain.setValueAtTime(getGain() * 0.3, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.05);
    osc.connect(gain).connect(audioCtx.destination);
    osc.start(); osc.stop(audioCtx.currentTime + 0.05);
}

function synthCowbell() {
    const osc1 = audioCtx.createOscillator();
    const osc2 = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc1.type = 'square'; osc1.frequency.value = 587;
    osc2.type = 'square'; osc2.frequency.value = 845;
    gain.gain.setValueAtTime(getGain() * 0.4, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.3);
    osc1.connect(gain); osc2.connect(gain); gain.connect(audioCtx.destination);
    osc1.start(); osc2.start();
    osc1.stop(audioCtx.currentTime + 0.3); osc2.stop(audioCtx.currentTime + 0.3);
}

function synthBleep() {
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(880, audioCtx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(440, audioCtx.currentTime + 0.2);
    gain.gain.setValueAtTime(getGain() * 0.5, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.2);
    osc.connect(gain).connect(audioCtx.destination);
    osc.start(); osc.stop(audioCtx.currentTime + 0.2);
}

// --- Build the board ---
const board = document.getElementById('board');
const keyMap = {};

sounds.forEach(s => {
    const btn = document.createElement('button');
    btn.className = 'pad';
    btn.style.background = s.color;
    btn.innerHTML = `${s.name}<span class="key-hint">${s.key}</span>`;
    btn.addEventListener('mousedown', () => trigger(s, btn));
    board.appendChild(btn);
    keyMap[s.key] = { sound: s, btn };
});

function trigger(sound, btn) {
    if (audioCtx.state === 'suspended') audioCtx.resume();
    sound.play();
    btn.classList.add('active');
    setTimeout(() => btn.classList.remove('active'), 120);
}

// Keyboard support
document.addEventListener('keydown', e => {
    const k = e.key.toUpperCase();
    if (keyMap[k]) {
        e.preventDefault();
        trigger(keyMap[k].sound, keyMap[k].btn);
    }
});
