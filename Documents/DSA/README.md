# Soundboard App

A simple browser-based soundboard with 8 synthesized drum/percussion pads.

## Features

- **8 sound pads**: Kick, Snare, Hi-Hat, Clap, Tom, Rim, Cowbell, Bleep
- **Keyboard shortcuts**: Q, W, E, R (top row) and A, S, D, F (bottom row)
- **Volume control**: Adjustable via slider
- **No external dependencies**: All sounds generated using the Web Audio API
- **Responsive design**: Adapts to smaller screens

## Usage

Open `index.html` in any modern browser. Click a pad or press the corresponding key to trigger a sound.

| Pad     | Key |
|---------|-----|
| Kick    | Q   |
| Snare   | W   |
| Hi-Hat  | E   |
| Clap    | R   |
| Tom     | A   |
| Rim     | S   |
| Cowbell | D   |
| Bleep   | F   |

## Files

- `index.html` — Page structure
- `style.css` — Styling and layout
- `script.js` — Audio synthesis and interaction logic

## Tech

Built with vanilla HTML, CSS, and JavaScript. Sounds are synthesized at runtime using the [Web Audio API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Audio_API) (oscillators, noise buffers, filters).
