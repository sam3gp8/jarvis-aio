/**
 * JARVIS Kiosk — Full-screen wall-tablet surface (/jarvis-kiosk).
 *
 * Hidden from the Home Assistant sidebar (sidebar_title=None) and reached from
 * the main panel's KIOSK button or directly via /jarvis-kiosk (optional
 * ?area=<room> URL parameter scopes incoming M14 `jarvis_show_on_screen` pushes
 * to that room, matching either HA area_id or area display name).
 *
 * Layout uses CSS Container Queries (`container-name: kiosk; container-type: size`)
 * so every Ambient tile fits cleanly on a single screen with zero scrolling across
 * landscape (16:10, 16:9, 4:3, 21:9, 1024x600) and portrait (3:4, 10:16, 9:16).
 *
 * Shares the 3D Residence rendering engine (`window.JARVIS3D` + `window.JarvisPanel`)
 * by lazy-loading the main panel module when not already present on `window`.
 */
(function () {
  "use strict";

  const KIOSK_CSS = `
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

  :host {
    display: block;
    position: relative;
    width: 100%;
    /* A DEFINITE height is required: .kiosk-frame below uses container-type:size
       (size containment), so an indefinite height:100% — indefinite because HA's
       ha-panel-custom host passes down no definite height — collapses the frame to
       0 (the /jarvis-kiosk black screen). 100vh first as a fallback for older
       WebViews; 100dvh for modern mobile browser chrome. */
    height: 100vh;
    height: 100dvh;
    min-height: 100vh;
    min-height: 100dvh;
    overflow: hidden;
    background: #03060d;
    color: #edf7fc;
    color-scheme: dark;
    font-family: 'Space Grotesk', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    -webkit-font-smoothing: antialiased;
    --bg-deep: #03060d;
    --bg-kiosk: #060b16;
    --tile-bg: rgba(10, 19, 36, 0.64);
    --tile-border: rgba(0, 229, 255, 0.14);
    --cyan: #00e5ff;
    --mint: #00f5a0;
    --amber: #ffb454;
    --crimson: #ff4d6d;
    --sky: #7dd3fc;
    --text-1: #edf7fc;
    --text-2: #b8cedd;
    --text-3: #7c96aa;
    --font-sans: 'Space Grotesk', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    --font-mono: 'JetBrains Mono', ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace;
  }

  .kiosk-frame {
    position: relative;
    width: 100%;
    /* MUST stay a definite height: container-type:size below applies size
       containment, so a non-definite height collapses this element to 0 and the
       whole kiosk renders as a black screen (measured 316x0 inside HA). Viewport
       units keep it definite in HA's panel layout, standalone, and tablet WebViews. */
    height: 100vh;
    height: 100dvh;
    container-name: kiosk;
    container-type: size;
    overflow: hidden;
    background:
      radial-gradient(ellipse 68% 45% at 50% -10%, rgba(0, 229, 255, 0.085) 0%, transparent 65%),
      radial-gradient(ellipse 46% 42% at 88% 108%, rgba(0, 128, 210, 0.07) 0%, transparent 60%),
      radial-gradient(ellipse 42% 38% at 10% 105%, rgba(0, 245, 160, 0.04) 0%, transparent 55%),
      var(--bg-kiosk);
    transition: box-shadow 0.3s ease;
  }
  .kiosk-frame::after {
    content: '';
    position: absolute;
    inset: 0;
    pointer-events: none;
    background: repeating-linear-gradient(
      to bottom,
      transparent 0,
      transparent 3px,
      rgba(0, 229, 255, 0.011) 3px,
      rgba(0, 229, 255, 0.011) 4px
    );
    z-index: 2;
  }
  .kiosk-frame.lockdown-active {
    box-shadow: inset 0 0 0 2px rgba(255, 77, 109, 0.62), inset 0 0 42px rgba(255, 77, 109, 0.22);
  }

  /* Ambient single-screen root (always 100% height, zero scrolling) */
  .ambient-screen {
    position: relative;
    z-index: 3;
    width: 100%;
    height: 100%;
    overflow: hidden;
    padding: clamp(10px, 2.2cqh, 22px) clamp(12px, 1.9cqw, 24px);
    display: grid;
    grid-template-rows: auto minmax(0, 1fr) auto;
    gap: clamp(9px, 1.7cqh, 16px);
  }

  /* Header */
  .k-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    min-height: 0;
  }
  .k-brand-group {
    display: flex;
    align-items: center;
    gap: clamp(8px, 1.2cqw, 14px);
    min-width: 0;
  }
  .k-wordmark {
    font-weight: 700;
    font-size: clamp(17px, 2.6cqh, 24px);
    letter-spacing: 0.38em;
    color: var(--cyan);
    text-shadow: 0 0 18px rgba(0, 229, 255, 0.42);
    white-space: nowrap;
    background: none;
    border: none;
    padding: 0;
    font-family: var(--font-sans);
    cursor: pointer;
  }
  .k-wordmark:hover { text-shadow: 0 0 24px rgba(0, 229, 255, 0.72); }
  .k-divider { height: 18px; width: 1px; background: rgba(0, 229, 255, 0.22); flex-shrink: 0; }
  .k-status-pill {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 11px;
    border-radius: 999px;
    background: rgba(0, 245, 160, 0.07);
    border: 1px solid rgba(0, 245, 160, 0.24);
    white-space: nowrap;
    transition: all 0.22s ease;
  }
  .k-status-pill.lockdown {
    background: rgba(255, 77, 109, 0.14);
    border-color: rgba(255, 77, 109, 0.5);
  }
  .k-status-pill.sleep {
    background: rgba(255, 180, 84, 0.12);
    border-color: rgba(255, 180, 84, 0.42);
  }
  .k-area-tag {
    font-family: var(--font-mono);
    font-size: 11px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--text-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
  .dot-pulse { animation: pulseGlow 2.4s ease-in-out infinite; }
  @keyframes pulseGlow {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.55; transform: scale(0.86); }
  }

  .lbl {
    font-family: var(--font-mono);
    font-size: clamp(9.5px, 1.25cqh, 11px);
    letter-spacing: 0.16em;
    color: var(--text-3);
    text-transform: uppercase;
    white-space: nowrap;
  }

  .talk-btn {
    display: inline-flex;
    align-items: center;
    gap: 9px;
    background: linear-gradient(135deg, rgba(0, 229, 255, 0.15), rgba(0, 145, 220, 0.08));
    border: 1px solid rgba(0, 229, 255, 0.45);
    border-radius: 999px;
    padding: clamp(7px, 1.1cqh, 11px) clamp(14px, 1.8cqw, 22px);
    cursor: pointer;
    color: #eafcff;
    font-family: var(--font-sans);
    font-weight: 600;
    font-size: clamp(12px, 1.5cqh, 14px);
    letter-spacing: 0.12em;
    white-space: nowrap;
    box-shadow: 0 0 24px rgba(0, 229, 255, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.12);
    transition: all 0.18s ease;
    flex-shrink: 0;
  }
  .talk-btn:hover {
    background: linear-gradient(135deg, rgba(0, 229, 255, 0.24), rgba(0, 145, 220, 0.14));
    border-color: rgba(0, 229, 255, 0.75);
  }

  .pbtn {
    font-family: var(--font-sans);
    font-size: 12px;
    font-weight: 600;
    color: var(--text-2);
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px;
    padding: 6px 12px;
    cursor: pointer;
    transition: all 0.16s ease;
  }
  .pbtn:hover { background: rgba(0, 229, 255, 0.1); border-color: rgba(0, 229, 255, 0.34); color: var(--text-1); }

  /* Default Landscape Grid */
  .k-grid {
    display: grid;
    grid-template-columns: minmax(0, 0.88fr) minmax(0, 1.58fr) minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) minmax(0, 1fr);
    grid-template-areas:
      "clock residence camera"
      "weather residence activity";
    gap: clamp(9px, 1.6cqh, 16px);
    min-height: 0;
    min-width: 0;
  }

  .tile {
    background: var(--tile-bg);
    border: 1px solid var(--tile-border);
    border-radius: 13px;
    padding: clamp(10px, 1.7cqh, 16px) clamp(12px, 1.5cqw, 18px);
    position: relative;
    overflow: hidden;
    min-height: 0;
    min-width: 0;
    backdrop-filter: blur(10px);
    box-shadow: 0 8px 26px rgba(0, 0, 0, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.04);
  }
  .tile::before {
    content: '';
    position: absolute;
    top: 0; left: 10%; right: 10%;
    height: 1px;
    background: linear-gradient(90deg, transparent, rgba(0, 229, 255, 0.52), transparent);
    pointer-events: none;
  }
  .tile-hd {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: clamp(4px, 0.9cqh, 10px);
    flex-shrink: 0;
  }

  /* Clock Tile */
  .tile-clock {
    grid-area: clock;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }
  .clock-time {
    font-weight: 600;
    font-size: clamp(38px, 7.6cqh, 70px);
    line-height: 0.96;
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
    color: #f0fbff;
    margin: 2px 0;
  }
  .clock-colon { color: var(--cyan); animation: colonBlink 2s steps(2, start) infinite; }
  @keyframes colonBlink { 50% { opacity: 0.28; } }
  .clock-greeting {
    font-size: clamp(12.5px, 1.8cqh, 16px);
    color: var(--text-2);
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .clock-next {
    margin-top: clamp(4px, 1cqh, 10px);
    padding-top: clamp(5px, 0.9cqh, 9px);
    border-top: 1px solid rgba(0, 229, 255, 0.1);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: clamp(11px, 1.45cqh, 12.5px);
    color: var(--text-2);
  }
  .clock-next span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .time-tag { font-family: var(--font-mono); font-size: clamp(10.5px, 1.35cqh, 11.5px); color: var(--cyan); flex-shrink: 0; }

  /* Weather Tile + Live Atmospheric Animations */
  .tile-weather {
    grid-area: weather;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    transition: background 0.55s ease, border-color 0.45s ease;
  }
  .tile-weather > :not(.wx-fx) { position: relative; z-index: 2; }
  .tile-weather[data-wx="snowy"] {
    background:
      radial-gradient(ellipse 85% 60% at 78% 10%, rgba(155, 228, 255, 0.16) 0%, transparent 66%),
      linear-gradient(180deg, rgba(11, 24, 44, 0.72) 0%, rgba(8, 17, 34, 0.78) 100%);
    border-color: rgba(145, 226, 255, 0.28);
  }
  .tile-weather[data-wx="rainy"] {
    background:
      radial-gradient(ellipse 80% 60% at 65% 0%, rgba(0, 195, 255, 0.16) 0%, transparent 68%),
      linear-gradient(180deg, rgba(8, 20, 38, 0.78) 0%, rgba(6, 15, 30, 0.84) 100%);
    border-color: rgba(0, 212, 255, 0.28);
  }
  .tile-weather[data-wx="lightning-rainy"] {
    background:
      radial-gradient(ellipse 85% 60% at 60% 0%, rgba(135, 165, 255, 0.18) 0%, transparent 68%),
      linear-gradient(180deg, rgba(11, 16, 36, 0.84) 0%, rgba(6, 11, 26, 0.88) 100%);
    border-color: rgba(145, 185, 255, 0.34);
  }
  .tile-weather[data-wx="clear-night"] {
    background:
      radial-gradient(ellipse 80% 60% at 84% 14%, rgba(56, 189, 248, 0.15) 0%, transparent 64%),
      linear-gradient(180deg, rgba(7, 15, 33, 0.78) 0%, rgba(6, 12, 26, 0.82) 100%);
  }
  .tile-weather[data-wx="sunny"] {
    background:
      radial-gradient(ellipse 75% 65% at 88% 8%, rgba(255, 190, 82, 0.24) 0%, rgba(255, 154, 60, 0.06) 48%, transparent 72%),
      rgba(12, 20, 36, 0.68);
    border-color: rgba(255, 186, 88, 0.3);
  }
  .tile-weather[data-wx="partlycloudy"] {
    background:
      radial-gradient(ellipse 70% 55% at 82% 14%, rgba(255, 196, 108, 0.16) 0%, transparent 62%),
      radial-gradient(ellipse 80% 50% at 25% 35%, rgba(125, 211, 252, 0.1) 0%, transparent 68%),
      rgba(10, 19, 36, 0.7);
  }
  .tile-weather[data-wx="fog"] {
    background:
      linear-gradient(180deg, rgba(16, 30, 48, 0.76) 0%, rgba(10, 22, 38, 0.72) 55%, rgba(20, 38, 56, 0.78) 100%);
    border-color: rgba(148, 196, 222, 0.24);
  }
  .tile-weather[data-wx="windy"] {
    background:
      radial-gradient(ellipse 75% 55% at 85% 30%, rgba(0, 245, 190, 0.12) 0%, transparent 65%),
      rgba(9, 19, 36, 0.7);
    border-color: rgba(0, 229, 255, 0.26);
  }

  .wx-fx {
    position: absolute;
    inset: 0;
    z-index: 1;
    pointer-events: none;
    overflow: hidden;
    border-radius: inherit;
    container-type: size;
  }

  .wx-flake {
    position: absolute;
    top: -12px;
    border-radius: 50%;
    background: radial-gradient(circle, #f4fcff 0%, rgba(165, 232, 255, 0.85) 55%, transparent 100%);
    box-shadow: 0 0 6px rgba(170, 235, 255, 0.65);
    will-change: transform, opacity;
    animation: wxSnowFall var(--dur, 6s) linear var(--del, 0s) infinite;
  }
  @keyframes wxSnowFall {
    0%   { transform: translate3d(0, -6cqh, 0); opacity: 0; }
    10%  { opacity: var(--op, 0.85); }
    50%  { transform: translate3d(var(--sway, 14px), 54cqh, 0); }
    88%  { opacity: var(--op, 0.85); }
    100% { transform: translate3d(calc(var(--sway, 14px) * -0.5), 112cqh, 0); opacity: 0; }
  }
  .wx-frost-sheen {
    position: absolute;
    left: -10%; right: -10%; bottom: -8px; height: 42%;
    background: radial-gradient(ellipse 70% 80% at 50% 100%, rgba(170, 235, 255, 0.16), transparent 72%);
    animation: wxBreath 5.5s ease-in-out infinite;
  }

  .wx-drop {
    position: absolute;
    top: -32px;
    width: 1.5px;
    border-radius: 999px;
    background: linear-gradient(180deg, transparent 0%, rgba(125, 211, 252, 0.25) 35%, rgba(0, 229, 255, 0.88) 100%);
    will-change: transform, opacity;
    animation: wxRainFall var(--dur, 1.05s) linear var(--del, 0s) infinite;
  }
  @keyframes wxRainFall {
    0%   { transform: translate3d(18px, -12cqh, 0) rotate(14deg); opacity: 0; }
    12%  { opacity: var(--op, 0.8); }
    88%  { opacity: var(--op, 0.75); }
    100% { transform: translate3d(-44px, 118cqh, 0) rotate(14deg); opacity: 0; }
  }
  .wx-rain-mist {
    position: absolute;
    left: 0; right: 0; bottom: 0; height: 34%;
    background: linear-gradient(0deg, rgba(0, 210, 255, 0.14) 0%, transparent 100%);
    animation: wxBreath 3.2s ease-in-out infinite;
  }

  .wx-storm-flash {
    position: absolute;
    inset: 0;
    background: radial-gradient(circle at 74% 18%, rgba(210, 235, 255, 0.65), rgba(110, 175, 255, 0.2) 55%, transparent 80%);
    opacity: 0;
    animation: wxLightningFlash 6.4s ease-out infinite;
  }
  .wx-storm-bolt {
    position: absolute;
    top: 4%;
    right: 12%;
    width: 48px;
    height: 92px;
    opacity: 0;
    filter: drop-shadow(0 0 10px rgba(155, 225, 255, 0.95));
    animation: wxLightningBolt 6.4s ease-out infinite;
  }
  @keyframes wxLightningFlash {
    0%, 76%, 80.5%, 83.5%, 100% { opacity: 0; }
    77.5% { opacity: 0.78; }
    79%   { opacity: 0.14; }
    81.8% { opacity: 0.56; }
  }
  @keyframes wxLightningBolt {
    0%, 76.5%, 80%, 83%, 100% { opacity: 0; transform: scale(0.96); }
    77.5% { opacity: 0.95; transform: scale(1); }
    79%   { opacity: 0.18; }
    81.5% { opacity: 0.75; transform: scale(1.02); }
  }

  .wx-star {
    position: absolute;
    border-radius: 50%;
    background: #dff6ff;
    box-shadow: 0 0 6px rgba(125, 211, 252, 0.9);
    animation: wxTwinkle var(--dur, 3.4s) ease-in-out var(--del, 0s) infinite;
  }
  @keyframes wxTwinkle {
    0%, 100% { opacity: 0.18; transform: scale(0.72); }
    50%      { opacity: 0.95; transform: scale(1.22); }
  }
  .wx-meteor {
    position: absolute;
    top: 14%;
    right: 8%;
    width: 68px;
    height: 1.5px;
    border-radius: 999px;
    background: linear-gradient(270deg, rgba(235, 250, 255, 0.98) 0%, rgba(0, 229, 255, 0.55) 35%, transparent 100%);
    transform-origin: right center;
    opacity: 0;
    animation: wxMeteorGlide 8.5s ease-out 1.4s infinite;
  }
  @keyframes wxMeteorGlide {
    0%, 84%, 100% { transform: translate3d(26px, -16px, 0) rotate(-26deg) scaleX(0.3); opacity: 0; }
    86%           { opacity: 0.95; }
    92%           { transform: translate3d(-115px, 52px, 0) rotate(-26deg) scaleX(1.1); opacity: 0; }
  }

  .wx-sun-halo {
    position: absolute;
    top: -42px;
    right: -36px;
    width: 158px;
    height: 158px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(255, 206, 108, 0.42) 0%, rgba(255, 166, 62, 0.14) 45%, transparent 72%);
    animation: wxSunPulse 5.2s ease-in-out infinite;
  }
  .wx-sun-rays {
    position: absolute;
    top: -64px;
    right: -58px;
    width: 204px;
    height: 204px;
    opacity: 0.34;
    background: repeating-conic-gradient(
      from 0deg,
      rgba(255, 205, 110, 0.34) 0deg 10deg,
      transparent 10deg 30deg
    );
    -webkit-mask-image: radial-gradient(circle, rgba(0, 0, 0, 0.95) 0%, transparent 68%);
    mask-image: radial-gradient(circle, rgba(0, 0, 0, 0.95) 0%, transparent 68%);
    animation: wxSpinSlow 36s linear infinite;
  }
  @keyframes wxSunPulse {
    0%, 100% { transform: scale(0.95); opacity: 0.85; }
    50%      { transform: scale(1.08); opacity: 1; }
  }
  @keyframes wxSpinSlow {
    from { transform: rotate(0deg); }
    to   { transform: rotate(360deg); }
  }

  .wx-cloud-band {
    position: absolute;
    border-radius: 999px;
    background: radial-gradient(ellipse at 50% 50%, rgba(180, 224, 245, 0.2), rgba(125, 195, 232, 0.06) 60%, transparent 78%);
    filter: blur(8px);
    animation: wxCloudDrift var(--dur, 18s) ease-in-out var(--del, 0s) infinite alternate;
  }
  @keyframes wxCloudDrift {
    0%   { transform: translate3d(-18%, 0, 0); }
    100% { transform: translate3d(20%, 0, 0); }
  }
  .wx-fog-layer {
    position: absolute;
    left: -25%; right: -25%;
    border-radius: 999px;
    background: linear-gradient(90deg, transparent 0%, rgba(170, 215, 238, 0.14) 28%, rgba(205, 235, 250, 0.22) 52%, rgba(170, 215, 238, 0.12) 76%, transparent 100%);
    filter: blur(10px);
    animation: wxFogGlide var(--dur, 14s) ease-in-out var(--del, 0s) infinite alternate;
  }
  @keyframes wxFogGlide {
    0%   { transform: translate3d(-12%, 0, 0); opacity: 0.45; }
    100% { transform: translate3d(12%, 0, 0); opacity: 0.88; }
  }

  .wx-wind-svg {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }
  .wx-wind-path {
    fill: none;
    stroke-linecap: round;
    stroke-dasharray: 72 220;
    animation: wxWindSweep var(--dur, 3.4s) linear var(--del, 0s) infinite;
  }
  @keyframes wxWindSweep {
    0%   { stroke-dashoffset: 292; opacity: 0; }
    15%  { opacity: 0.72; }
    85%  { opacity: 0.65; }
    100% { stroke-dashoffset: -120; opacity: 0; }
  }
  @keyframes wxBreath {
    0%, 100% { opacity: 0.55; }
    50%      { opacity: 1; }
  }

  .wx-icon-spin { transform-origin: 24px 24px; animation: wxSpinSlow 24s linear infinite; }
  .wx-icon-float { animation: wxFloat 4.2s ease-in-out infinite; }
  .wx-icon-moon { transform-origin: 24px 24px; animation: wxMoonRock 6s ease-in-out infinite; }
  .wx-icon-drop { animation: wxIconDrop 1.2s linear infinite; }
  .wx-icon-drop.d2 { animation-delay: 0.38s; }
  .wx-icon-drop.d3 { animation-delay: 0.76s; }
  .wx-icon-flake { animation: wxIconFlake 2.2s ease-in-out infinite; }
  .wx-icon-flake.f2 { animation-delay: 0.7s; }
  .wx-icon-flake.f3 { animation-delay: 1.4s; }
  .wx-icon-bolt { animation: wxIconBolt 3.2s ease-in-out infinite; }
  .wx-icon-wind { stroke-dasharray: 28 16; animation: wxIconWind 2.1s linear infinite; }
  .wx-icon-wind.w2 { animation-delay: 0.55s; }
  @keyframes wxFloat {
    0%, 100% { transform: translateY(0); }
    50%      { transform: translateY(-2.4px); }
  }
  @keyframes wxMoonRock {
    0%, 100% { transform: rotate(-4deg); }
    50%      { transform: rotate(5deg); }
  }
  @keyframes wxIconDrop {
    0%   { transform: translate(0, -3px); opacity: 0; }
    25%  { opacity: 1; }
    100% { transform: translate(-2.5px, 7px); opacity: 0; }
  }
  @keyframes wxIconFlake {
    0%   { transform: translate(0, -2px); opacity: 0.25; }
    50%  { transform: translate(2px, 3px); opacity: 1; }
    100% { transform: translate(-1px, 7px); opacity: 0.15; }
  }
  @keyframes wxIconBolt {
    0%, 74%, 82%, 100% { opacity: 0.55; }
    77% { opacity: 1; filter: drop-shadow(0 0 4px #ffd87a); }
  }
  @keyframes wxIconWind {
    from { stroke-dashoffset: 44; }
    to   { stroke-dashoffset: 0; }
  }
  @media (prefers-reduced-motion: reduce) {
    .wx-fx *, .wx-icon *, .dot-pulse, .clock-colon, .voice-orb { animation: none !important; }
  }

  .wx-main {
    display: flex;
    align-items: center;
    gap: clamp(8px, 1.1cqw, 14px);
    min-width: 0;
  }
  .wx-icon { width: clamp(32px, 5cqh, 46px); height: clamp(32px, 5cqh, 46px); flex-shrink: 0; }
  .wx-temp {
    font-weight: 600;
    font-size: clamp(34px, 6cqh, 52px);
    line-height: 1;
    font-variant-numeric: tabular-nums;
    color: #f0fbff;
    text-shadow: 0 2px 14px rgba(3, 10, 22, 0.72);
    flex-shrink: 0;
  }
  .wx-meta { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .wx-cond {
    font-size: clamp(13px, 1.8cqh, 16px);
    font-weight: 500;
    color: var(--text-1);
    text-shadow: 0 1px 10px rgba(3, 10, 22, 0.7);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .wx-hi-lo {
    font-family: var(--font-mono);
    font-size: clamp(9.5px, 1.2cqh, 11px);
    letter-spacing: 0.06em;
    color: var(--text-2);
    opacity: 0.78;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .wx-foot {
    margin-top: clamp(4px, 1cqh, 10px);
    padding-top: clamp(5px, 0.9cqh, 9px);
    border-top: 1px solid rgba(0, 229, 255, 0.14);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    font-size: clamp(11px, 1.4cqh, 12.5px);
    color: var(--text-2);
  }
  .wx-note { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .indoor-chip {
    font-family: var(--font-mono);
    font-size: clamp(9.5px, 1.25cqh, 11px);
    color: var(--mint);
    background: rgba(4, 14, 24, 0.62);
    border: 1px solid rgba(0, 245, 160, 0.26);
    border-radius: 6px;
    padding: 2px 7px;
    white-space: nowrap;
    flex-shrink: 0;
  }

  /* HERO: Rotatable 3D Residence Tile */
  .tile-residence {
    grid-area: residence;
    display: flex;
    flex-direction: column;
    padding: clamp(10px, 1.6cqh, 16px) clamp(12px, 1.5cqw, 18px) clamp(9px, 1.3cqh, 14px);
    background:
      radial-gradient(ellipse 75% 58% at 50% 54%, rgba(0, 229, 255, 0.075) 0%, transparent 72%),
      rgba(9, 17, 33, 0.72);
  }
  .seg-group {
    display: inline-flex;
    background: rgba(3, 9, 18, 0.72);
    border: 1px solid rgba(0, 229, 255, 0.18);
    border-radius: 8px;
    padding: 2px;
    gap: 2px;
  }
  .seg-btn {
    font-family: var(--font-mono);
    font-size: clamp(9.5px, 1.2cqh, 11px);
    letter-spacing: 0.06em;
    color: var(--text-3);
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 3px 7px;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .seg-btn:hover { color: var(--text-1); }
  .seg-btn.on { background: rgba(0, 229, 255, 0.2); color: #eafcff; }

  .res-stage {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: grab;
    user-select: none;
    touch-action: none;
    overflow: hidden;
  }
  .res-stage:active { cursor: grabbing; }
  #house3d-mount { position: relative; z-index: 1; width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; }
  .res-stage svg { width: 100%; height: 100%; display: block; }
  .res-loading { font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.12em; color: var(--text-3); text-transform: uppercase; }

  .res-hint {
    position: absolute;
    top: 4px;
    left: 50%;
    transform: translateX(-50%);
    font-family: var(--font-mono);
    font-size: 10.5px;
    letter-spacing: 0.07em;
    color: var(--text-2);
    background: rgba(4, 10, 20, 0.74);
    border: 1px solid rgba(0, 229, 255, 0.22);
    border-radius: 999px;
    padding: 3px 11px;
    pointer-events: none;
    transition: opacity 0.4s ease;
    white-space: nowrap;
    z-index: 4;
  }
  .res-hint.hidden { opacity: 0; }

  .res-float-tools {
    position: absolute;
    bottom: 6px;
    right: 2px;
    display: flex;
    align-items: center;
    gap: 5px;
    z-index: 4;
  }
  .res-scrub {
    position: absolute;
    left: 8px;
    bottom: 6px;
    right: 150px;
    max-width: 320px;
    display: flex;
    align-items: center;
    gap: 7px;
    z-index: 4;
  }
  .res-scrub[hidden] { display: none; }
  .res-scrub-now {
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.05em;
    color: var(--text-2);
    background: rgba(5, 12, 24, 0.8);
    border: 1px solid rgba(120, 160, 210, 0.25);
    border-radius: 6px;
    padding: 2px 7px;
    cursor: pointer;
    white-space: nowrap;
  }
  .res-scrub-now:hover { color: #e8f0fb; }
  .res-scrub-range {
    flex: 1 1 auto;
    min-width: 56px;
    accent-color: #6ab6ff;
    cursor: pointer;
  }
  .res-scrub-label {
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--text-2);
    min-width: 42px;
    text-align: right;
    white-space: nowrap;
  }
  .mini-tool {
    font-family: var(--font-mono);
    font-size: 10.5px;
    letter-spacing: 0.05em;
    color: var(--text-2);
    background: rgba(5, 12, 24, 0.8);
    border: 1px solid rgba(0, 229, 255, 0.2);
    border-radius: 7px;
    padding: 4px 8px;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .mini-tool:hover { border-color: rgba(0, 229, 255, 0.5); color: #fff; }
  .mini-tool.on { background: rgba(0, 229, 255, 0.18); border-color: rgba(0, 229, 255, 0.58); color: #eafcff; }

  .res-angle-readout {
    position: absolute;
    bottom: 8px;
    left: 2px;
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--text-3);
    pointer-events: none;
    z-index: 4;
  }
  /* The orbit-angle readout and the forecast scrubber both anchor to the
     bottom-left. When the scrubber is visible (Wx on + a forecast loaded) its
     "Now" button would sit on top of the readout, so lift the readout clear of
     the scrubber row. The host toggles .scrub-on when the scrubber shows. */
  .res-stage.scrub-on .res-angle-readout { bottom: 30px; }

  .room-pop {
    position: absolute;
    top: 32px;
    left: 50%;
    transform: translateX(-50%) translateY(-6px);
    opacity: 0;
    pointer-events: none;
    z-index: 6;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    border-radius: 11px;
    background: rgba(6, 14, 28, 0.95);
    border: 1px solid rgba(0, 229, 255, 0.44);
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.58);
    transition: all 0.18s ease;
    white-space: nowrap;
  }
  .room-pop.show { opacity: 1; pointer-events: auto; transform: translateX(-50%) translateY(0); }
  .room-pop-name { font-size: 12.5px; font-weight: 600; color: var(--text-1); }
  .room-pop-sub { font-family: var(--font-mono); font-size: 10.5px; color: var(--text-3); }
  .room-pop-btn {
    font-family: var(--font-sans);
    font-size: 11.5px;
    font-weight: 600;
    padding: 5px 10px;
    border-radius: 7px;
    border: 1px solid rgba(255, 180, 84, 0.52);
    background: rgba(255, 180, 84, 0.16);
    color: #ffe3b8;
    cursor: pointer;
  }
  .room-pop-btn.off { border-color: rgba(0, 229, 255, 0.36); background: rgba(0, 229, 255, 0.1); color: #d6f5ff; }
  .room-pop-close { background: none; border: none; color: var(--text-3); font-size: 16px; cursor: pointer; line-height: 1; }

  .res-footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding-top: clamp(6px, 1cqh, 10px);
    border-top: 1px solid rgba(0, 229, 255, 0.12);
    flex-shrink: 0;
  }
  .presence-list { display: flex; align-items: center; gap: 6px; min-width: 0; overflow: hidden; }
  .p-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: clamp(10.5px, 1.3cqh, 12px);
    color: var(--text-1);
    background: rgba(255, 255, 255, 0.035);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 999px;
    padding: 4px 9px;
    white-space: nowrap;
    transition: all 0.16s ease;
  }
  .p-chip.away { color: var(--text-3); }
  .res-metrics {
    display: flex;
    align-items: center;
    gap: 8px;
    font-family: var(--font-mono);
    font-size: clamp(10px, 1.25cqh, 11px);
    color: var(--text-2);
    white-space: nowrap;
    flex-shrink: 0;
  }

  /* Camera Tile */
  .tile-camera {
    grid-area: camera;
    padding: 0;
    cursor: pointer;
    display: flex;
    flex-direction: column;
  }
  .cam-viewport {
    position: relative;
    flex: 1;
    min-height: 0;
    background: #050a12;
    overflow: hidden;
  }
  .cam-viewport img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .cam-empty {
    width: 100%;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-family: var(--font-mono);
    font-size: 11px;
    letter-spacing: 0.12em;
    color: var(--text-3);
    text-transform: uppercase;
  }
  .cam-scan {
    position: absolute;
    inset: 0;
    background:
      linear-gradient(to bottom, rgba(3, 8, 16, 0.65) 0%, transparent 32%, transparent 62%, rgba(3, 8, 16, 0.85) 100%),
      repeating-linear-gradient(to bottom, transparent 0, transparent 2px, rgba(0, 0, 0, 0.18) 2px, rgba(0, 0, 0, 0.18) 3px);
    pointer-events: none;
  }
  .cam-top {
    position: absolute;
    top: 10px; left: 12px; right: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    z-index: 2;
  }
  .cam-live {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: rgba(3, 9, 18, 0.68);
    border: 1px solid rgba(0, 245, 160, 0.28);
    border-radius: 999px;
    padding: 3px 9px;
  }
  .cam-bottom {
    position: absolute;
    bottom: 10px; left: 12px; right: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 6px;
    z-index: 2;
  }
  .cam-motion {
    font-size: clamp(10.5px, 1.35cqh, 12px);
    color: var(--text-1);
    background: rgba(3, 9, 18, 0.74);
    border: 1px solid rgba(255, 255, 255, 0.08);
    padding: 4px 9px;
    border-radius: 7px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cam-dots { display: inline-flex; gap: 5px; background: rgba(3, 9, 18, 0.74); padding: 4px 7px; border-radius: 999px; flex-shrink: 0; }
  .cam-dot-btn { width: 7px; height: 7px; border-radius: 50%; border: none; background: rgba(255, 255, 255, 0.28); cursor: pointer; padding: 0; }
  .cam-dot-btn.on { background: var(--cyan); box-shadow: 0 0 8px var(--cyan); transform: scale(1.2); }

  /* Activity Tile */
  .tile-activity {
    grid-area: activity;
    display: flex;
    flex-direction: column;
  }
  .act-list {
    display: flex;
    flex-direction: column;
    justify-content: space-evenly;
    gap: clamp(4px, 0.8cqh, 10px);
    overflow: hidden;
    flex: 1;
    min-height: 0;
  }
  .act-row {
    display: flex;
    align-items: center;
    gap: 9px;
    min-height: 0;
  }
  .act-body {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
  }
  .act-text {
    font-size: clamp(11.5px, 1.48cqh, 13px);
    color: var(--text-1);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .act-time {
    font-family: var(--font-mono);
    font-size: clamp(10px, 1.25cqh, 11px);
    color: var(--text-3);
    flex-shrink: 0;
  }

  /* Bottom Quick Actions Dock */
  .k-dock {
    display: grid;
    grid-template-columns: 1.3fr 1fr 1fr 1fr;
    gap: clamp(8px, 1.1cqw, 14px);
    flex-shrink: 0;
  }
  .dock-btn {
    position: relative;
    overflow: hidden;
    height: clamp(44px, 6.8cqh, 58px);
    border-radius: 11px;
    padding: 0 clamp(10px, 1.2cqw, 16px);
    cursor: pointer;
    font-family: var(--font-sans);
    font-size: clamp(12px, 1.55cqh, 14px);
    font-weight: 600;
    color: var(--text-1);
    background: rgba(12, 22, 42, 0.74);
    border: 1px solid rgba(0, 229, 255, 0.22);
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    white-space: nowrap;
    transition: all 0.18s ease;
  }
  .dock-btn:hover { background: rgba(0, 229, 255, 0.13); border-color: rgba(0, 229, 255, 0.48); }
  .dock-btn.active { background: rgba(0, 229, 255, 0.18); border-color: rgba(0, 229, 255, 0.68); color: #fff; }
  .dock-btn.confirming { background: rgba(255, 180, 84, 0.18); border-color: rgba(255, 180, 84, 0.74); color: #ffebd0; }
  .dock-lockdown {
    justify-content: space-between;
    background: rgba(255, 77, 109, 0.07);
    border-color: rgba(255, 77, 109, 0.34);
  }
  .dock-lockdown.armed {
    background: rgba(255, 77, 109, 0.24);
    border-color: rgba(255, 77, 109, 0.85);
  }
  .dock-lockdown.confirming {
    background: rgba(255, 77, 109, 0.2);
    border-color: rgba(255, 77, 109, 0.82);
    color: #ffd9e0;
  }
  .switch-track {
    width: 40px; height: 22px; border-radius: 999px;
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 77, 109, 0.35);
    position: relative; flex-shrink: 0;
  }
  .switch-thumb {
    position: absolute; top: 2px; left: 2px;
    width: 16px; height: 16px; border-radius: 50%;
    background: #6b8194; transition: all 0.2s ease;
  }
  .dock-lockdown.armed .switch-track { background: rgba(255, 77, 109, 0.4); border-color: #ff4d6d; }
  .dock-lockdown.armed .switch-thumb { left: 20px; background: #ff4d6d; box-shadow: 0 0 10px #ff4d6d; }
  .confirm-bar { position: absolute; bottom: 0; left: 0; height: 3px; width: 0%; background: var(--amber); pointer-events: none; }
  .dock-lockdown .confirm-bar { background: var(--crimson); }

  /* CONTAINER QUERIES — Single-Screen Fit Across ALL Aspect Ratios & Orientations */
  @container kiosk (max-aspect-ratio: 1 / 1) {
    .ambient-screen {
      padding: clamp(12px, 1.8cqh, 20px) clamp(12px, 2.4cqw, 20px);
      gap: clamp(10px, 1.3cqh, 14px);
    }
    .k-area-tag { display: none; }
    .k-grid {
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      grid-template-rows: minmax(0, 0.72fr) minmax(0, 1.75fr) minmax(0, 0.95fr);
      grid-template-areas:
        "clock weather"
        "residence residence"
        "camera activity";
      gap: clamp(10px, 1.25cqh, 14px);
    }
    .clock-time { font-size: clamp(38px, 5.4cqh, 58px); }
    .wx-temp { font-size: clamp(34px, 4.6cqh, 48px); }
    .k-dock {
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .dock-btn { height: clamp(46px, 4.8cqh, 54px); }
  }

  @container kiosk (max-width: 480px) {
    .k-divider, .k-status-pill { display: none; }
    .wx-icon { display: none; }
    .p-chip.away { display: none; }
    .res-angle-readout { display: none; }
    .res-hint { display: none; }
    .k-grid {
      grid-template-rows: minmax(0, 0.68fr) minmax(0, 1.55fr) minmax(0, 1.05fr);
    }
  }

  @container kiosk (min-aspect-ratio: 1 / 1) and (max-height: 660px) {
    .ambient-screen { padding: clamp(8px, 1.8cqh, 12px) clamp(10px, 1.4cqw, 16px); gap: clamp(7px, 1.4cqh, 10px); }
    .k-grid { gap: clamp(7px, 1.4cqh, 10px); }
    .tile { padding: clamp(8px, 1.5cqh, 11px) clamp(10px, 1.2cqw, 14px); border-radius: 11px; }
    .tile-camera { padding: 0; }
    .clock-time { font-size: clamp(28px, 7.2cqh, 46px); }
    .wx-temp { font-size: clamp(26px, 5.8cqh, 38px); }
    .wx-icon { width: clamp(26px, 5cqh, 34px); height: clamp(26px, 5cqh, 34px); }
    .dock-btn { height: clamp(36px, 7cqh, 44px); font-size: clamp(11px, 1.9cqh, 12.5px); }
    .p-chip { padding: 3px 7px; font-size: 10.5px; }
    .res-hint { display: none; }
  }

  @container kiosk (max-width: 1080px) {
    .p-chip.away { display: none; }
  }

  @container kiosk (min-aspect-ratio: 1 / 1) and (max-aspect-ratio: 1.42 / 1) {
    .k-grid {
      grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.42fr) minmax(0, 1fr);
    }
    .k-area-tag { display: none; }
  }

  @container kiosk (min-aspect-ratio: 1.85 / 1) {
    .k-grid {
      grid-template-columns: minmax(0, 0.82fr) minmax(0, 1.72fr) minmax(0, 0.96fr);
    }
  }

  /* M14 PUSH TAKEOVER OVERLAY */
  .push-overlay {
    position: absolute; inset: 0; z-index: 20;
    background: #04070d;
    opacity: 0; pointer-events: none; transform: scale(1.015);
    transition: opacity 0.26s ease, transform 0.26s ease;
    display: flex; flex-direction: column; justify-content: space-between;
  }
  .push-overlay.open { opacity: 1; pointer-events: auto; transform: scale(1); }
  .push-bg { position: absolute; inset: 0; z-index: 0; background: #04070d; }
  .push-bg img, .push-bg iframe { width: 100%; height: 100%; display: block; border: none; object-fit: cover; }
  .push-scrims {
    position: absolute; inset: 0; z-index: 1; pointer-events: none;
    background:
      linear-gradient(to bottom, rgba(2, 6, 14, 0.88) 0%, transparent 26%, transparent 56%, rgba(2, 6, 14, 0.95) 100%),
      repeating-linear-gradient(to bottom, transparent 0, transparent 2px, rgba(0, 0, 0, 0.14) 2px, rgba(0, 0, 0, 0.14) 3px);
  }
  .push-overlay.dashboard-mode .push-scrims {
    background: linear-gradient(to bottom, rgba(2, 6, 14, 0.86) 0%, transparent 16%, transparent 82%, rgba(2, 6, 14, 0.9) 100%);
  }
  .push-top, .push-bottom { position: relative; z-index: 2; padding: clamp(14px, 2.5cqh, 24px) clamp(16px, 2.4cqw, 28px); pointer-events: none; }
  .push-top-row, .push-bottom-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
  .push-bottom-row { align-items: flex-end; }
  .push-meta-pill {
    display: inline-flex; align-items: center; gap: 10px;
    background: rgba(4, 10, 20, 0.74); border: 1px solid rgba(0, 229, 255, 0.24);
    border-radius: 999px; padding: 7px 14px; backdrop-filter: blur(8px);
    pointer-events: auto;
  }
  .push-headline { font-size: clamp(24px, 4.2cqh, 38px); font-weight: 600; line-height: 1.06; color: #f4fcff; margin-top: 6px; }
  .push-sub { font-size: clamp(13px, 1.8cqh, 15px); color: var(--text-2); margin-top: 6px; }
  .push-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; pointer-events: auto; }
  .push-chip {
    font-family: var(--font-sans); font-size: 13px; font-weight: 600; color: var(--text-1);
    background: rgba(6, 15, 28, 0.8); border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 999px; padding: 10px 15px; cursor: pointer;
  }
  .push-chip:hover { border-color: rgba(0, 229, 255, 0.52); background: rgba(0, 229, 255, 0.14); }
  .push-chip.confirming { border-color: rgba(255, 180, 84, 0.8); background: rgba(255, 180, 84, 0.22); color: #ffebd0; }
  .push-home-btn {
    font-family: var(--font-sans); font-size: 13.5px; font-weight: 600; letter-spacing: 0.1em; color: #eafcff;
    background: rgba(0, 229, 255, 0.16); border: 1px solid rgba(0, 229, 255, 0.58);
    border-radius: 999px; padding: 11px 20px; cursor: pointer;
  }
  .push-home-btn:hover { background: rgba(0, 229, 255, 0.26); }

  /* TAP TO TALK OVERLAY */
  .talk-overlay {
    position: absolute; inset: 0; z-index: 25;
    background: rgba(3, 8, 17, 0.85); backdrop-filter: blur(14px);
    opacity: 0; pointer-events: none; transition: opacity 0.2s ease;
    display: flex; align-items: center; justify-content: center; padding: 20px;
  }
  .talk-overlay.open { opacity: 1; pointer-events: auto; }
  .talk-card {
    width: 100%; max-width: 580px;
    background: rgba(9, 18, 35, 0.95); border: 1px solid rgba(0, 229, 255, 0.36);
    border-radius: 16px; padding: 20px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.68);
    display: flex; flex-direction: column; gap: 14px;
  }
  .orb-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .orb-left { display: flex; align-items: center; gap: 12px; }
  .voice-orb {
    width: 44px; height: 44px; border-radius: 50%; flex-shrink: 0;
    border: none; cursor: pointer;
    background: radial-gradient(circle at 35% 35%, #7ef6ff, #00b8e6 60%, #033047 100%);
    box-shadow: 0 0 24px rgba(0, 229, 255, 0.55);
    animation: orbBreath 1.8s ease-in-out infinite;
  }
  .voice-orb.idle {
    opacity: 0.72;
    box-shadow: 0 0 12px rgba(0, 229, 255, 0.3);
    animation: none;
  }
  @keyframes orbBreath {
    0%, 100% { transform: scale(1); }
    50% { transform: scale(1.08); }
  }
  .talk-reply {
    font-size: 13.5px; line-height: 1.48; color: var(--text-1);
    background: rgba(0, 229, 255, 0.06); border: 1px solid rgba(0, 229, 255, 0.16);
    border-radius: 10px; padding: 12px 14px;
    max-height: 160px; overflow-y: auto;
  }
  .prompt-chips { display: flex; flex-wrap: wrap; gap: 7px; }
  .q-chip {
    font-family: var(--font-sans); font-size: 12px; color: var(--text-2);
    background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(0, 229, 255, 0.22);
    border-radius: 999px; padding: 6px 12px; cursor: pointer;
  }
  .q-chip:hover { background: rgba(0, 229, 255, 0.14); color: #fff; }
  .talk-form { display: flex; gap: 8px; }
  .talk-input {
    flex: 1; background: rgba(3, 9, 18, 0.85); border: 1px solid rgba(0, 229, 255, 0.26);
    border-radius: 9px; padding: 10px 13px; color: var(--text-1); font-size: 13.5px; outline: none;
    font-family: var(--font-sans);
  }
  .talk-input:focus { border-color: rgba(0, 229, 255, 0.65); }
  .talk-send {
    background: rgba(0, 229, 255, 0.18); border: 1px solid rgba(0, 229, 255, 0.54);
    border-radius: 9px; padding: 0 16px; color: #eafcff; font-weight: 600; cursor: pointer;
    font-family: var(--font-sans);
  }
  .talk-send:disabled { opacity: 0.5; cursor: wait; }

  .k-toast {
    position: absolute; bottom: 76px; left: 50%; transform: translateX(-50%) translateY(8px);
    opacity: 0; pointer-events: none; z-index: 30;
    background: rgba(6, 16, 32, 0.94); border: 1px solid rgba(0, 229, 255, 0.44);
    border-radius: 999px; padding: 7px 16px; font-size: 12.5px; color: #eafcff;
    transition: all 0.2s ease; white-space: nowrap; max-width: 90%; overflow: hidden; text-overflow: ellipsis;
  }
  .k-toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
  `;

  // Map every standard Home Assistant weather.* condition onto one of our 8
  // live atmospheric themes + human-friendly labels.
  const HA_WX_THEME = {
    "snowy": "snowy",
    "snowy-rainy": "snowy",
    "hail": "snowy",
    "rainy": "rainy",
    "pouring": "rainy",
    "lightning": "lightning-rainy",
    "lightning-rainy": "lightning-rainy",
    "clear-night": "clear-night",
    "sunny": "sunny",
    "partlycloudy": "partlycloudy",
    "cloudy": "fog",
    "fog": "fog",
    "windy": "windy",
    "windy-variant": "windy",
    "exceptional": "fog",
  };
  const HA_WX_LABEL = {
    "snowy": "Snow",
    "snowy-rainy": "Snow & rain",
    "hail": "Hail",
    "rainy": "Rain",
    "pouring": "Heavy rain",
    "lightning": "Lightning",
    "lightning-rainy": "Thunderstorm",
    "clear-night": "Clear night",
    "sunny": "Sunny",
    "partlycloudy": "Partly cloudy",
    "cloudy": "Cloudy",
    "fog": "Fog",
    "windy": "Windy",
    "windy-variant": "Windy",
    "exceptional": "Severe weather",
  };

  // Unified icon + atmospheric FX table (single source of truth for all 8 themes)
  function rainDrops(count, fast) {
    let out = '<div class="wx-rain-mist"></div>';
    for (let i = 0; i < count; i++) {
      const left = ((i * 41 + 5) % 104) - 2;
      const h = 16 + ((i * 11) % 18);
      const dur = ((fast ? 0.68 : 0.88) + ((i * 7) % 10) * 0.045).toFixed(2);
      const del = (-((i * 31) % 24) * 0.08).toFixed(2);
      const op = (0.28 + ((i * 19) % 52) / 100).toFixed(2);
      out += `<span class="wx-drop" style="left:${left}%;height:${h}px;--dur:${dur}s;--del:${del}s;--op:${op}"></span>`;
    }
    return out;
  }

  const WX_THEMES = {
    "snowy": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <path class="wx-icon-float" d="M14 27h21a6.5 6.5 0 0 0 1.2-12.9A9 9 0 0 0 18.6 12a7 7 0 0 0-4.6 15Z" fill="rgba(165,232,255,0.18)" stroke="#9be4ff" stroke-width="1.8" stroke-linejoin="round"/>
        <circle class="wx-icon-flake" cx="17" cy="33" r="1.8" fill="#e6f9ff"/>
        <circle class="wx-icon-flake f2" cx="24" cy="35" r="2.1" fill="#00e5ff"/>
        <circle class="wx-icon-flake f3" cx="31" cy="33" r="1.7" fill="#e6f9ff"/>
      </svg>`,
      fx: () => {
        let out = '<div class="wx-frost-sheen"></div>';
        for (let i = 0; i < 24; i++) {
          const left = ((i * 37 + 7) % 96) + 2;
          const size = 2.2 + ((i * 19) % 36) / 10;
          const dur = (4.6 + ((i * 13) % 38) / 10).toFixed(2);
          const del = (-((i * 73) % 70) / 10).toFixed(2);
          const sway = (((i % 2 === 0 ? 1 : -1) * (8 + (i * 7) % 16))).toFixed(0);
          const op = (0.36 + ((i * 17) % 52) / 100).toFixed(2);
          const blur = size < 3.2 ? "filter:blur(0.7px);" : "";
          out += `<span class="wx-flake" style="left:${left}%;width:${size.toFixed(1)}px;height:${size.toFixed(1)}px;--dur:${dur}s;--del:${del}s;--sway:${sway}px;--op:${op};${blur}"></span>`;
        }
        return out;
      },
    },
    "rainy": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <path class="wx-icon-float" d="M14 26h21a6.5 6.5 0 0 0 1.2-12.9A9 9 0 0 0 18.6 11a7 7 0 0 0-4.6 15Z" fill="rgba(0,212,255,0.16)" stroke="#38d8ff" stroke-width="1.8" stroke-linejoin="round"/>
        <line class="wx-icon-drop" x1="18" y1="30" x2="16" y2="36" stroke="#00e5ff" stroke-width="2" stroke-linecap="round"/>
        <line class="wx-icon-drop d2" x1="25" y1="30" x2="23" y2="37" stroke="#7dd3fc" stroke-width="2" stroke-linecap="round"/>
        <line class="wx-icon-drop d3" x1="32" y1="30" x2="30" y2="36" stroke="#00e5ff" stroke-width="2" stroke-linecap="round"/>
      </svg>`,
      fx: () => rainDrops(22, false),
    },
    "lightning-rainy": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <path class="wx-icon-float" d="M13 25h22a6.5 6.5 0 0 0 1.2-12.9A9 9 0 0 0 18.4 10a7 7 0 0 0-5.4 15Z" fill="rgba(135,175,255,0.22)" stroke="#93c5fd" stroke-width="1.8" stroke-linejoin="round"/>
        <polygon class="wx-icon-bolt" points="25,24 20,33 24.5,33 22.5,41 30.5,30.5 25.8,30.5 28.5,24" fill="#ffd266" stroke="#fff3c4" stroke-width="0.7" stroke-linejoin="round"/>
        <line class="wx-icon-drop" x1="15" y1="29" x2="13.5" y2="35" stroke="#00e5ff" stroke-width="1.8" stroke-linecap="round"/>
        <line class="wx-icon-drop d3" x1="34" y1="29" x2="32.5" y2="35" stroke="#7dd3fc" stroke-width="1.8" stroke-linecap="round"/>
      </svg>`,
      fx: () => rainDrops(28, true) + `<div class="wx-storm-flash"></div><svg class="wx-storm-bolt" viewBox="0 0 48 92" fill="none"><polyline points="28,0 16,36 27,36 12,86 36,44 25,44 35,8" fill="none" stroke="#e0f4ff" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/></svg>`,
    },
    "clear-night": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <g class="wx-icon-moon">
          <path d="M29.5 11.5A12.5 12.5 0 1 0 38 30.2 10.5 10.5 0 0 1 29.5 11.5Z" fill="rgba(0,229,255,0.2)" stroke="#00e5ff" stroke-width="1.8" stroke-linejoin="round"/>
        </g>
        <circle cx="35" cy="13" r="1.5" fill="#7dd3fc"/>
        <circle cx="40" cy="18.5" r="1.1" fill="#e0f7ff" opacity="0.8"/>
        <path d="M12 37h22" stroke="rgba(0,229,255,0.26)" stroke-width="1.2" stroke-linecap="round"/>
      </svg>`,
      fx: () => {
        let out = '<div class="wx-meteor"></div>';
        for (let i = 0; i < 18; i++) {
          const left = ((i * 43 + 9) % 92) + 4;
          const top = ((i * 29 + 11) % 72) + 6;
          const size = (1.4 + ((i * 7) % 16) / 10).toFixed(1);
          const dur = (2.4 + ((i * 11) % 28) / 10).toFixed(2);
          const del = (-((i * 17) % 36) / 10).toFixed(2);
          out += `<span class="wx-star" style="left:${left}%;top:${top}%;width:${size}px;height:${size}px;--dur:${dur}s;--del:${del}s"></span>`;
        }
        return out;
      },
    },
    "sunny": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <g class="wx-icon-spin" stroke="#ffb84d" stroke-width="1.9" stroke-linecap="round">
          <line x1="24" y1="6" x2="24" y2="10.5"/><line x1="24" y1="37.5" x2="24" y2="42"/>
          <line x1="6" y1="24" x2="10.5" y2="24"/><line x1="37.5" y1="24" x2="42" y2="24"/>
          <line x1="11.3" y1="11.3" x2="14.5" y2="14.5"/><line x1="33.5" y1="33.5" x2="36.7" y2="36.7"/>
          <line x1="36.7" y1="11.3" x2="33.5" y2="14.5"/><line x1="14.5" y1="33.5" x2="11.3" y2="36.7"/>
        </g>
        <circle cx="24" cy="24" r="8.8" fill="rgba(255,190,82,0.28)" stroke="#ffd074" stroke-width="1.9"/>
      </svg>`,
      fx: () => '<div class="wx-sun-rays"></div><div class="wx-sun-halo"></div>',
    },
    "partlycloudy": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <circle cx="30" cy="16" r="6.5" fill="rgba(255,194,92,0.3)" stroke="#ffc462" stroke-width="1.7"/>
        <path class="wx-icon-float" d="M12 34h21a6 6 0 0 0 1-11.9A8.2 8.2 0 0 0 18.2 20a6.5 6.5 0 0 0-6.2 14Z" fill="rgba(160,224,250,0.2)" stroke="#7dd3fc" stroke-width="1.8" stroke-linejoin="round"/>
      </svg>`,
      fx: () => `
        <div class="wx-sun-halo" style="width:126px;height:126px;top:-38px;right:-26px;opacity:0.7"></div>
        <div class="wx-cloud-band" style="top:16%;left:8%;width:72%;height:42px;--dur:16s;--del:-3s"></div>
        <div class="wx-cloud-band" style="top:44%;left:26%;width:66%;height:34px;--dur:21s;--del:-9s"></div>
        <div class="wx-cloud-band" style="top:64%;left:-6%;width:58%;height:28px;--dur:14s;--del:-5s"></div>`,
    },
    "fog": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <path class="wx-icon-float" d="M14 24h20a5.8 5.8 0 0 0 1-11.5A8 8 0 0 0 19.2 11a6.2 6.2 0 0 0-5.2 13Z" fill="rgba(160,208,232,0.18)" stroke="#9ac6dc" stroke-width="1.7"/>
        <line x1="10" y1="30" x2="36" y2="30" stroke="#7dd3fc" stroke-width="1.8" stroke-linecap="round" opacity="0.72"/>
        <line x1="14" y1="35.5" x2="39" y2="35.5" stroke="#9ac6dc" stroke-width="1.8" stroke-linecap="round" opacity="0.52"/>
      </svg>`,
      fx: () => `
        <div class="wx-fog-layer" style="top:18%;height:34px;--dur:13s;--del:-2s"></div>
        <div class="wx-fog-layer" style="top:46%;height:42px;--dur:18s;--del:-8s"></div>
        <div class="wx-fog-layer" style="top:72%;height:36px;--dur:15s;--del:-5s"></div>`,
    },
    "windy": {
      icon: () => `<svg viewBox="0 0 48 48" width="100%" height="100%" fill="none">
        <path class="wx-icon-wind" d="M7 19h23a4.5 4.5 0 1 0-4.5-4.5" stroke="#00e5ff" stroke-width="2" stroke-linecap="round"/>
        <path class="wx-icon-wind w2" d="M7 26h28a4 4 0 1 1-4 4" stroke="#7dd3fc" stroke-width="2" stroke-linecap="round"/>
        <path class="wx-icon-wind" d="M11 33h14a3.2 3.2 0 1 1-3.2 3.2" stroke="#00f5a0" stroke-width="1.8" stroke-linecap="round" opacity="0.8"/>
      </svg>`,
      fx: () => `<svg class="wx-wind-svg" viewBox="0 0 320 180" preserveAspectRatio="none">
        <path class="wx-wind-path" d="M-20,38 C60,22 140,56 235,34 C272,26 300,32 340,26" stroke="rgba(0,229,255,0.45)" stroke-width="1.4" style="--dur:2.8s;--del:0s"/>
        <path class="wx-wind-path" d="M-20,76 C75,92 165,58 260,82 C292,90 315,78 340,72" stroke="rgba(125,211,252,0.42)" stroke-width="1.2" style="--dur:3.5s;--del:-1.1s"/>
        <path class="wx-wind-path" d="M-20,114 C65,100 155,128 245,106 C285,96 312,110 340,104" stroke="rgba(0,245,160,0.34)" stroke-width="1.2" style="--dur:3.1s;--del:-2.2s"/>
        <path class="wx-wind-path" d="M-20,146 C85,134 175,156 270,138 C302,132 320,142 340,136" stroke="rgba(0,229,255,0.28)" stroke-width="1" style="--dur:3.9s;--del:-0.6s"/>
      </svg>`,
    },
  };

  const GENERIC_LOCK_WORDS = new Set(["door", "lock", "cam", "camera", "sensor", "main", "sub", "hd", "sd", "video", "stream", "feed", "smart"]);

  function normArea(s) {
    return String(s || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  }

  function finiteNum(val) {
    if (val === null || val === undefined || val === "") return null;
    const n = Number(val);
    return Number.isFinite(n) ? n : null;
  }

  function fmtTemp(val) {
    const n = finiteNum(val);
    if (n === null) return "--°";
    const r = Math.round(n);
    return (r < 0 ? "−" + Math.abs(r) : String(r)) + "°";
  }

  function safeDashboardPath(raw) {
    const s = String(raw || "").trim();
    if (!s || /[\x00-\x1f\\]/.test(s) || /^[a-z][a-z0-9+.-]*:/i.test(s) || s.startsWith("//")) {
      return null;
    }
    const clean = s.replace(/^\/+/, "");
    if (!clean) return null;
    try {
      const origin = (typeof window !== "undefined" && window.location && window.location.origin) || "http://localhost";
      const parsed = new URL("/" + clean, origin);
      if (parsed.origin !== origin) return null;
      if (parsed.pathname === "/jarvis-kiosk" || parsed.pathname.startsWith("/jarvis-kiosk/")) return null;
      return parsed.pathname + parsed.search + parsed.hash;
    } catch (_) {
      return null;
    }
  }

  class JarvisKiosk extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._hass = null;
      this._config = null;
      this._liveData = null;
      this._lockdownActive = false;
      this._mmwave = null;
      this._activities = [];
      this._mode = "normal";
      this._panelHelper = null;
      this._engineLoading = false;
      this._engineQueued = false;
      this._rendered = false;

      // 3D viewport state
      this._theta = 35;
      this._pitch = 30;
      this._zoom = 1;
      this._floor = "all";
      this._showRoof = true;
      this._showCams = false;
      this._showWx = true;
      try {
        const wxPref = window.localStorage.getItem("jarvis_house3d_wx");
        if (wxPref !== null) this._showWx = wxPref !== "0";
      } catch (_) {}
      this._wx3dCtl = null;
      this._wx3dFcEntity = null;   // Tier 4: entity whose forecast we last fetched
      this._wx3dFcAt = 0;          // Tier 4: when we last fetched the forecast (ms)
      this._autoOrbit = false;
      this._boxKey = null;
      this._box = null;
      this._dragging = false;
      this._pointers = new Map();
      this._pinchStartDist = 0;
      this._pinchStartZoom = 1;
      this._selectedRoom = null;
      this._selectedRoomLights = [];
      this._popoverGen = 0;
      this._last3dSig = "";
      this._lastPresenceSig = "";
      this._lastClockMin = "";
      this._render3dRaf = null;

      // Camera tile & push feed state
      this._cams = [];
      this._activeCamIdx = 0;
      this._lastCamKey = "";
      this._camGen = 0;
      this._camRefreshTimer = null;
      this._camWatchdog = null;

      // Weather state
      this._lastWxTheme = null;

      // Push takeover state
      this._pushSec = 48;
      this._pushTimer = null;
      this._pushGen = 0;
      this._pushRefreshTimer = null;
      this._pushWatchdog = null;
      this._pushLockEntity = null;
      this._pushLockName = "";
      this._pushUnlockArmed = false;
      this._pushUnlockTimer = null;

      // Tap-to-talk state
      this._convId = null;
      this._talkBusy = false;
      this._recognition = null;
      this._listening = false;

      // Timers & subscriptions
      this._clockTimer = null;
      this._pollTimer = null;
      this._orbitTimer = null;
      this._toastTimer = null;
      this._animFrame = null;
      this._pendingTimeouts = new Set();
      this._twoTapResetters = [];
      this._unsubs = [];
      this._subscribedConn = null;
      this._subGen = 0;
      this._onKeyDown = (e) => {
        if (e.key === "Escape") {
          this._closeTalk();
          this._closePush();
          this._closeRoomPopover();
        }
      };

      this._areaScope = this._readUrlArea();
    }

    set panel(p) {
      this._config = (p && p.config) || {};
      if (this._hass) this._ensureEngine();
    }

    set hass(h) {
      const first = !this._hass;
      this._hass = h;
      if (!this._rendered) this._renderShell();
      if (this._panelHelper) this._panelHelper._hass = h;
      if (first) {
        this._scheduleEngineLoad();
        this._fetchAll();
        if (this.isConnected) this._startTimers();
      }
      if (h && h.connection && h.connection !== this._subscribedConn && this.isConnected) {
        this._subscribeEvents(h.connection);
      }
      this._syncFromStates();
    }

    connectedCallback() {
      if (!this._rendered) this._renderShell();
      window.addEventListener("keydown", this._onKeyDown);
      if (this._hass) {
        if (!this._clockTimer) this._startTimers();
        if (this._hass.connection && this._hass.connection !== this._subscribedConn) {
          this._subscribeEvents(this._hass.connection);
        }
        if (!this._panelHelper) this._scheduleEngineLoad();
        this._syncResidence3dWeather();
      }
    }

    disconnectedCallback() {
      window.removeEventListener("keydown", this._onKeyDown);
      this._stopTimers();
      this._stopRecognition();
      this._unsubscribeEvents();
      if (this._wx3dCtl) {
        this._wx3dCtl.destroy();
        this._wx3dCtl = null;
      }
    }

    _readUrlArea() {
      try {
        const sp = new URLSearchParams(window.location.search || "");
        return (sp.get("area") || sp.get("room") || "").trim();
      } catch (_) {
        return "";
      }
    }

    _esc(s) {
      return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
      })[c]);
    }

    _el(id) {
      return this.shadowRoot ? this.shadowRoot.getElementById(id) : null;
    }

    _setTrackedTimeout(fn, ms) {
      const id = setTimeout(() => {
        this._pendingTimeouts.delete(id);
        if (this.isConnected) fn();
      }, ms);
      this._pendingTimeouts.add(id);
      return id;
    }

    _navigatePanel(path) {
      try {
        window.history.pushState(null, "", path);
        window.dispatchEvent(new CustomEvent("location-changed"));
      } catch (_) {}
    }

    // ── Shared 3D engine lazy loader ──────────────────────────────────────
    _scheduleEngineLoad() {
      // If HA sets `el.hass` before `el.panel`, yield a microtask so `set panel`
      // can supply the cache-busted `panel_module_url` first.
      if (window.JARVIS3D && window.JarvisPanel) {
        this._initPanelHelper();
        return;
      }
      if (this._config && this._config.panel_module_url) {
        this._ensureEngine();
        return;
      }
      if (this._engineQueued) return;
      this._engineQueued = true;
      Promise.resolve().then(() => {
        this._engineQueued = false;
        this._ensureEngine();
      });
    }

    async _ensureEngine() {
      if (window.JARVIS3D && window.JarvisPanel) {
        this._initPanelHelper();
        return;
      }
      if (this._engineLoading) return;
      this._engineLoading = true;
      const url = (this._config && this._config.panel_module_url) || "/jarvis_panel_static/jarvis-panel.js";
      try {
        await import(url);
      } catch (err) {
        console.warn("JARVIS kiosk: failed to lazy-load main panel module", err);
      } finally {
        this._engineLoading = false;
      }
      if (!this.isConnected) return;
      if (window.JARVIS3D && window.JarvisPanel) {
        this._initPanelHelper();
      }
    }

    _initPanelHelper() {
      if (this._panelHelper || typeof window.JarvisPanel !== "function") return;
      const helper = new window.JarvisPanel();
      helper._hass = this._hass;
      helper._liveData = this._validLiveData();
      helper._mmwave = this._mmwave;
      helper._currentFloor = this._floor;
      helper._hideRoof = !this._showRoof;
      helper._house3dShowCameras = this._showCams;
      this._panelHelper = helper;
      this._ensureWeather3dStyles();
      this._renderStoreyButtons();
      this._syncResidence3dWeather();
      this._renderResidence3d();
    }

    _validLiveData() {
      return (this._liveData && this._liveData.status && this._liveData.meta && this._liveData.dominant && Array.isArray(this._liveData.areas))
        ? this._liveData
        : null;
    }

    // ── Timers & Subscriptions ────────────────────────────────────────────
    _startTimers() {
      this._stopTimers();
      this._updateClock();
      this._clockTimer = setInterval(() => this._updateClock(), 1000);
      this._pollTimer = setInterval(() => this._fetchAll(), 20000);
      if (this._autoOrbit) this._startOrbitLoop();
    }

    _startOrbitLoop() {
      if (this._orbitTimer) return;
      this._orbitTimer = setInterval(() => {
        const overlayOpen = this._el("push-overlay")?.classList.contains("open")
          || this._el("talk-overlay")?.classList.contains("open");
        if (this._autoOrbit && !this._dragging && !overlayOpen && window.JARVIS3D) {
          this._theta = (this._theta + 0.45) % 360;
          this._renderResidence3d();
        }
      }, 33);
    }

    _stopOrbitLoop() {
      if (this._orbitTimer) {
        clearInterval(this._orbitTimer);
        this._orbitTimer = null;
      }
    }

    _clearCamFeedTimers(isPush) {
      if (isPush) {
        this._pushGen += 1;
        if (this._pushRefreshTimer) { clearInterval(this._pushRefreshTimer); this._pushRefreshTimer = null; }
        if (this._pushWatchdog) { clearTimeout(this._pushWatchdog); this._pushWatchdog = null; }
      } else {
        this._camGen += 1;
        if (this._camRefreshTimer) { clearInterval(this._camRefreshTimer); this._camRefreshTimer = null; }
        if (this._camWatchdog) { clearTimeout(this._camWatchdog); this._camWatchdog = null; }
      }
    }

    _stopTimers() {
      [this._clockTimer, this._pollTimer, this._pushTimer].forEach((t) => { if (t) clearInterval(t); });
      this._clockTimer = this._pollTimer = this._pushTimer = null;
      this._stopOrbitLoop();
      this._clearCamFeedTimers(false);
      this._clearCamFeedTimers(true);
      if (this._toastTimer) { clearTimeout(this._toastTimer); this._toastTimer = null; }
      if (this._pushUnlockTimer) { clearTimeout(this._pushUnlockTimer); this._pushUnlockTimer = null; }
      if (this._animFrame) { cancelAnimationFrame(this._animFrame); this._animFrame = null; }
      if (this._render3dRaf) { cancelAnimationFrame(this._render3dRaf); this._render3dRaf = null; }
      this._pendingTimeouts.forEach((id) => clearTimeout(id));
      this._pendingTimeouts.clear();
      this._twoTapResetters.forEach((fn) => fn());
    }

    async _subscribeEvents(conn) {
      this._unsubscribeEvents();
      this._subscribedConn = conn;
      const gen = ++this._subGen;
      if (!conn || typeof conn.subscribeEvents !== "function") return;
      try {
        const unsub = await conn.subscribeEvents(
          (ev) => this._onPushEvent((ev && ev.data) || {}),
          "jarvis_show_on_screen"
        );
        if (typeof unsub === "function") {
          // If disconnected or connection changed mid-await, release immediately.
          if (gen !== this._subGen || !this.isConnected) {
            try { unsub(); } catch (_) {}
          } else {
            this._unsubs.push(unsub);
          }
        }
      } catch (err) {
        console.warn("JARVIS kiosk: failed to subscribe jarvis_show_on_screen", err);
      }
    }

    _unsubscribeEvents() {
      this._subGen += 1;
      this._unsubs.forEach((u) => { try { u(); } catch (_) {} });
      this._unsubs = [];
      this._subscribedConn = null;
    }

    // ── Backend data polling ──────────────────────────────────────────────
    async _fetchAll() {
      if (!this._hass || typeof this._hass.callWS !== "function") return;
      try {
        const [panelRes, actRes, mmRes, modeRes] = await Promise.allSettled([
          this._hass.callWS({ type: "jarvis/get_panel_data" }),
          this._hass.callWS({ type: "jarvis/get_activity_log", hours: 24, limit: 4 }),
          this._hass.callWS({ type: "jarvis/mmwave_overview" }),
          this._hass.callWS({ type: "jarvis/mode", action: "status" }),
        ]);
        if (panelRes.status === "fulfilled" && panelRes.value) {
          this._liveData = panelRes.value;
          if (panelRes.value.lockdown) {
            this._lockdownActive = !!panelRes.value.lockdown.active;
          }
          if (this._panelHelper) this._panelHelper._liveData = this._validLiveData();
        }
        if (actRes.status === "fulfilled" && actRes.value && Array.isArray(actRes.value.entries)) {
          this._activities = actRes.value.entries;
        }
        if (mmRes.status === "fulfilled" && mmRes.value) {
          this._mmwave = mmRes.value;
          if (this._panelHelper) this._panelHelper._mmwave = this._mmwave;
        }
        if (modeRes.status === "fulfilled" && modeRes.value) {
          const activeMode = modeRes.value.active || modeRes.value.mode;
          if (activeMode) this._mode = String(activeMode);
        }
      } catch (_) {}
      this._syncAll();
    }

    _syncAll() {
      this._syncHeaderAndStatus();
      this._updateClock();
      this._syncWeather();
      this._renderStoreyButtons();
      this._last3dSig = "";
      this._renderResidence3d();
      this._syncPresenceAndMetrics();
      this._syncCameraList();
      this._renderCameraTile();
      this._renderActivity();
      this._syncDockButtons();
    }

    _house3dWeatherGrade() {
      return (this._showWx && this._wx3dCtl && typeof this._wx3dCtl.getGrade === "function")
        ? this._wx3dCtl.getGrade() : null;
    }

    _compute3dStateSig() {
      const st = (this._hass && this._hass.states) || {};
      const lit = [];
      for (const k of Object.keys(st)) {
        if (k.startsWith("light.") && st[k].state === "on") {
          const b = st[k].attributes && st[k].attributes.brightness;
          lit.push(k + ":" + (b != null ? b : 1));
        }
      }
      const doors = (this._liveData && this._liveData.doors) ? JSON.stringify(this._liveData.doors) : "";
      const mm = this._mmwave && this._mmwave.summary ? this._mmwave.summary.rooms_detecting : 0;
      const wg = this._house3dWeatherGrade();
      const wgs = wg ? wg.sig : "";
      return `${this._floor}|${this._showRoof}|${this._showCams}|${this._showWx}|${wgs}|${lit.join(",")}|${doors}|${mm}`;
    }

    _syncFromStates() {
      this._syncHeaderAndStatus();
      this._updateClock();
      this._syncWeather();
      this._syncPresenceAndMetrics();
      if (!this._cams.length) this._syncCameraList();
      this._renderCameraTile();
      // Only schedule a 3D SVG rebuild when 3D-relevant state actually changed
      // (and never tear down the SVG mid-drag).
      if (!this._dragging && window.JARVIS3D && this._panelHelper) {
        const sig = this._compute3dStateSig();
        if (sig !== this._last3dSig) {
          this._last3dSig = sig;
          if (!this._render3dRaf) {
            this._render3dRaf = requestAnimationFrame(() => {
              this._render3dRaf = null;
              if (!this._dragging) this._renderResidence3d();
            });
          }
        }
      }
    }

    // ── Shell markup & wiring ─────────────────────────────────────────────
    _renderShell() {
      this._rendered = true;
      const areaLabel = this._areaScope ? `${this._areaScope} screen` : "Kiosk screen";
      this.shadowRoot.innerHTML = `<style>${KIOSK_CSS}</style>
      <div class="kiosk-frame" id="kiosk-frame">
        <div class="ambient-screen">
          <header class="k-header">
            <div class="k-brand-group">
              <button class="k-wordmark" id="k-wordmark" title="Open JARVIS Command Center">JARVIS</button>
              <div class="k-divider"></div>
              <div class="k-status-pill" id="sys-status-pill">
                <span class="dot dot-pulse" id="sys-dot" style="background:var(--mint);box-shadow:0 0 10px var(--mint)"></span>
                <span class="lbl" id="sys-status-text" style="color:var(--mint)">Systems nominal</span>
              </div>
              <span class="k-area-tag" id="k-area-tag">${this._esc(areaLabel)}</span>
            </div>

            <button class="talk-btn" id="btn-talk" aria-label="Tap to talk to Jarvis">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>
                <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
                <line x1="12" x2="12" y1="19" y2="22"/>
              </svg>
              <span>TAP TO TALK</span>
            </button>
          </header>

          <main class="k-grid">
            <!-- CLOCK -->
            <section class="tile tile-clock" aria-label="Clock and greeting">
              <div>
                <div class="lbl" id="clock-date">—</div>
                <div class="clock-time" id="clock-time"><span id="clock-hh">--</span><span class="clock-colon">:</span><span id="clock-mm">--</span></div>
                <div class="clock-greeting" id="clock-greeting">Welcome home.</div>
              </div>
              <div class="clock-next">
                <span id="clock-next-txt">Schedule clear</span>
                <span class="time-tag" id="clock-next-time"></span>
              </div>
            </section>

            <!-- WEATHER -->
            <section class="tile tile-weather" id="tile-weather" data-wx="clear-night" aria-label="Outside weather and indoor climate">
              <div class="wx-fx" id="wx-fx" aria-hidden="true"></div>
              <div class="tile-hd">
                <span class="lbl">Weather · outside</span>
                <span class="lbl" id="wx-loc">—</span>
              </div>
              <div class="wx-main">
                <div class="wx-icon" id="wx-icon-mount" aria-hidden="true"></div>
                <div class="wx-temp" id="wx-temp">--°</div>
                <div class="wx-meta">
                  <div class="wx-cond" id="wx-cond">Loading…</div>
                  <div class="wx-hi-lo" id="wx-hi-lo"></div>
                </div>
              </div>
              <div class="wx-foot">
                <span class="wx-note" id="wx-note">Waiting for weather sensor</span>
                <span class="indoor-chip" id="wx-indoor">In —</span>
              </div>
            </section>

            <!-- ROTATABLE 3D RESIDENCE HERO -->
            <section class="tile tile-residence" aria-label="Interactive 3D residence view">
              <div class="tile-hd">
                <div style="display:flex;align-items:center;gap:9px;min-width:0">
                  <span class="lbl">Residence · 3D</span>
                  <span class="lbl" id="res-mode-lbl" style="color:var(--cyan)">Home</span>
                </div>
                <div class="seg-group" id="floor-tabs" role="tablist" aria-label="Storey filter">
                  <button class="seg-btn on" data-floor="all">All</button>
                </div>
              </div>

              <div class="res-stage" id="res-stage">
                <div class="res-hint" id="res-hint">Drag to rotate · Pinch to zoom · Tap lamps</div>

                <div class="room-pop" id="room-pop">
                  <div>
                    <div class="room-pop-name" id="pop-name">Room</div>
                    <div class="room-pop-sub" id="pop-sub">—</div>
                  </div>
                  <button class="room-pop-btn" id="pop-toggle">Toggle</button>
                  <button class="room-pop-close" id="pop-close" aria-label="Close">&times;</button>
                </div>

                <div id="house3d-mount"><span class="res-loading">Loading 3D residence…</span></div>

                <div class="res-angle-readout" id="angle-readout">35° · 30°</div>
                <div class="res-float-tools">
                  <button class="mini-tool on" id="tool-roof">Roof</button>
                  <button class="mini-tool" id="tool-cams">Cams</button>
                  <button class="mini-tool ${this._showWx ? "on" : ""}" id="tool-wx" title="Toggle live weather on 3D residence">Wx</button>
                  <button class="mini-tool" id="tool-orbit">Orbit</button>
                  <button class="mini-tool" id="tool-reset">Reset</button>
                </div>

                <div class="res-scrub" id="res-scrub" hidden>
                  <button class="res-scrub-now" id="res-scrub-now" title="Back to now">Now</button>
                  <input class="res-scrub-range" id="res-scrub-range" type="range" min="0" max="0" value="0" step="1" aria-label="Forecast hour">
                  <span class="res-scrub-label" id="res-scrub-label">Now</span>
                </div>
              </div>

              <div class="res-footer">
                <div class="presence-list" id="presence-list"></div>
                <div class="res-metrics">
                  <span id="lit-count">0 lit</span>
                  <span style="color:rgba(0,229,255,0.3)">·</span>
                  <span id="perim-status" style="color:var(--mint)">Secure</span>
                </div>
              </div>
            </section>

            <!-- LIVE CAMERA -->
            <section class="tile tile-camera" id="tile-camera" aria-label="Live security camera">
              <div class="cam-viewport" id="cam-viewport">
                <div class="cam-empty" id="cam-empty">No camera configured</div>
                <div class="cam-scan"></div>
                <div class="cam-top">
                  <span class="cam-live" id="cam-live-badge">
                    <span class="dot dot-pulse" style="background:var(--mint);box-shadow:0 0 8px var(--mint)"></span>
                    <span class="lbl" id="cam-live-lbl" style="color:#dff7fc;font-size:10px">Live</span>
                  </span>
                  <span class="lbl" id="cam-name" style="color:#d2e7f4;background:rgba(3,9,18,.7);padding:3px 8px;border-radius:6px">—</span>
                </div>
                <div class="cam-bottom">
                  <span class="cam-motion" id="cam-motion">Ready</span>
                  <div class="cam-dots" id="cam-dots" aria-label="Switch camera"></div>
                </div>
              </div>
            </section>

            <!-- RECENT ACTIVITY -->
            <section class="tile tile-activity" aria-label="Recent home activity">
              <div class="tile-hd">
                <span class="lbl">Activity</span>
                <span class="lbl">Last 4</span>
              </div>
              <div class="act-list" id="act-list"></div>
            </section>
          </main>

          <!-- BOTTOM QUICK ACTIONS DOCK -->
          <footer class="k-dock" aria-label="Quick home actions">
            <button class="dock-btn dock-lockdown" id="act-lockdown" aria-label="Toggle lockdown mode">
              <span style="display:flex;align-items:center;gap:8px;min-width:0">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#ff7c94" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0">
                  <rect width="18" height="11" x="3" y="11" rx="2" ry="2"/>
                  <path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                </svg>
                <span id="lockdown-lbl" style="font-family:var(--font-mono);font-size:11px;letter-spacing:.14em;color:#ff8ca1;overflow:hidden;text-overflow:ellipsis">LOCKDOWN</span>
              </span>
              <span style="display:flex;align-items:center;gap:8px;flex-shrink:0">
                <span class="lbl" id="lockdown-state" style="font-size:10px">OFF</span>
                <span class="switch-track"><span class="switch-thumb"></span></span>
              </span>
              <span class="confirm-bar" id="lockdown-bar"></span>
            </button>

            <button class="dock-btn" id="act-goodnight">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="var(--cyan)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0">
                <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>
              </svg>
              <span>Good night</span>
            </button>

            <button class="dock-btn" id="act-alloff">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="var(--amber)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0">
                <path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/>
                <path d="M9 18h6"/><path d="M10 22h4"/>
              </svg>
              <span id="alloff-lbl">All lights off</span>
              <span class="confirm-bar" id="alloff-bar"></span>
            </button>

            <button class="dock-btn" id="act-away">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="var(--cyan)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/>
                <polyline points="16 17 21 12 16 7"/>
                <line x1="21" x2="9" y1="12" y2="12"/>
              </svg>
              <span id="away-lbl">Away mode</span>
            </button>
          </footer>
        </div>

        <!-- M14 PUSH TAKEOVER OVERLAY -->
        <div class="push-overlay" id="push-overlay" role="dialog" aria-label="Now showing push view">
          <div class="push-bg" id="push-bg-mount"></div>
          <div class="push-scrims"></div>

          <div class="push-top">
            <div class="push-top-row">
              <div style="display:flex;align-items:center;gap:12px">
                <div class="k-wordmark" style="font-size:18px;cursor:default">JARVIS</div>
                <div class="k-divider" style="height:16px"></div>
                <span style="display:inline-flex;align-items:center;gap:7px">
                  <span class="dot dot-pulse" style="background:var(--crimson);box-shadow:0 0 12px var(--crimson)"></span>
                  <span class="lbl" id="push-kind-lbl" style="color:#ffb3c0">Showing now · M14 push</span>
                </span>
              </div>
              <div class="push-meta-pill">
                <span class="lbl" id="push-area-lbl" style="letter-spacing:.1em;color:var(--text-2)">${this._esc(areaLabel)}</span>
                <span style="width:1px;height:13px;background:rgba(0,229,255,.26)"></span>
                <span class="lbl" id="push-countdown" style="letter-spacing:.1em;color:#eafcff">Back to home 0:48</span>
              </div>
            </div>
            <div style="margin-top:12px">
              <span class="cam-live" style="padding:4px 11px">
                <span class="dot dot-pulse" style="background:var(--mint);box-shadow:0 0 10px var(--mint)"></span>
                <span class="lbl" id="push-badge" style="color:#dff6fb;font-size:10.5px">Live</span>
              </span>
            </div>
          </div>

          <div class="push-bottom">
            <div class="push-bottom-row">
              <div>
                <div class="lbl" id="push-source" style="color:var(--text-2)">Camera</div>
                <div class="push-headline" id="push-headline">Live feed</div>
                <div class="push-sub" id="push-sub"></div>
              </div>
              <div class="push-actions">
                <button class="push-chip" id="push-extend">+60s</button>
                <button class="push-chip" id="push-unlock" style="display:none">Unlock door</button>
                <button class="push-home-btn" id="push-dismiss">BACK TO HOME</button>
              </div>
            </div>
          </div>
        </div>

        <!-- TAP TO TALK OVERLAY -->
        <div class="talk-overlay" id="talk-overlay" role="dialog" aria-label="Talk to Jarvis">
          <div class="talk-card">
            <div class="orb-row">
              <div class="orb-left">
                <button class="voice-orb" id="talk-orb" type="button" title="Tap to listen"></button>
                <div>
                  <div id="talk-title" style="font-size:17px;font-weight:600;color:#f0fbff">Ask JARVIS</div>
                  <div class="lbl" id="talk-mode-sub" style="margin-top:3px;letter-spacing:.1em">Tap a prompt or type below</div>
                </div>
              </div>
              <button class="pbtn" id="talk-close" type="button">Close</button>
            </div>
            <div class="talk-reply" id="talk-reply">How can I help?</div>
            <div class="prompt-chips">
              <button class="q-chip" type="button" data-cmd="Status report">Status report</button>
              <button class="q-chip" type="button" data-cmd="What is the weather?">What's the weather?</button>
              <button class="q-chip" type="button" data-cmd="Turn off all lights">Turn off all lights</button>
              <button class="q-chip" type="button" data-cmd="Are all doors locked?">Are all doors locked?</button>
            </div>
            <form class="talk-form" id="talk-form">
              <input class="talk-input" id="talk-input" type="text" placeholder="Type a command for JARVIS…" autocomplete="off">
              <button class="talk-send" id="talk-send" type="submit">Send</button>
            </form>
          </div>
        </div>

        <div class="k-toast" id="k-toast"></div>
      </div>`;

      this._wireControls();
    }

    _wireControls() {
      const wm = this._el("k-wordmark");
      if (wm) wm.addEventListener("click", () => this._navigatePanel("/jarvis"));

      // 3D Stage drag-to-orbit, 2-finger pinch-to-zoom, wheel zoom, and lamp taps
      const stage = this._el("res-stage");
      let sx = 0, sy = 0, startTheta = 0, startPitch = 0;

      const onLampHit = (e) => {
        const hit = e.target && e.target.closest && e.target.closest(".lamp-hit");
        if (!hit) return false;
        e.stopPropagation();
        e.preventDefault();
        const roomKey = hit.getAttribute("data-room");
        if (roomKey) this._openRoomPopover(roomKey);
        return true;
      };

      const pinchDist = () => {
        const pts = Array.from(this._pointers.values());
        if (pts.length < 2) return 0;
        return Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      };

      stage.addEventListener("pointerdown", (e) => {
        if (e.target && e.target.closest && e.target.closest(".res-float-tools, .room-pop")) return;
        if (this._pointers.size === 0 && onLampHit(e)) return;
        if (this._animFrame) { cancelAnimationFrame(this._animFrame); this._animFrame = null; }
        this._autoOrbit = false;
        this._stopOrbitLoop();
        const orbBtn = this._el("tool-orbit");
        if (orbBtn) orbBtn.classList.remove("on");

        const pid = e.pointerId != null ? e.pointerId : 0;
        this._pointers.set(pid, { x: e.clientX, y: e.clientY });
        if (stage.setPointerCapture && e.pointerId != null) {
          try { stage.setPointerCapture(e.pointerId); } catch (_) {}
        }

        if (this._pointers.size === 1) {
          this._dragging = true;
          sx = e.clientX;
          sy = e.clientY;
          startTheta = this._theta;
          startPitch = this._pitch;
        } else if (this._pointers.size === 2) {
          this._dragging = false;
          this._pinchStartDist = pinchDist() || 1;
          this._pinchStartZoom = this._zoom;
          this._closeRoomPopover();
        }
      });

      stage.addEventListener("pointermove", (e) => {
        const pid = e.pointerId != null ? e.pointerId : 0;
        if (!this._pointers.has(pid)) return;
        this._pointers.set(pid, { x: e.clientX, y: e.clientY });

        if (this._pointers.size >= 2 && this._pinchStartDist > 0) {
          const d = pinchDist();
          if (d > 0) {
            this._zoom = Math.max(0.75, Math.min(1.65, this._pinchStartZoom * (d / this._pinchStartDist)));
            this._applyZoom();
          }
          return;
        }
        if (!this._dragging) return;
        const dx = e.clientX - sx;
        const dy = e.clientY - sy;
        if (Math.hypot(dx, dy) > 4) {
          const hint = this._el("res-hint");
          if (hint) hint.classList.add("hidden");
          this._closeRoomPopover();
        }
        this._theta = startTheta - dx * 0.5;
        this._pitch = Math.max(8, Math.min(82, startPitch + dy * 0.35));
        this._renderResidence3d();
      });

      const endPointer = (e) => {
        const pid = e.pointerId != null ? e.pointerId : 0;
        this._pointers.delete(pid);
        if (this._pointers.size === 1) {
          const [rem] = this._pointers.values();
          sx = rem.x;
          sy = rem.y;
          startTheta = this._theta;
          startPitch = this._pitch;
          this._dragging = true;
        } else if (this._pointers.size === 0) {
          this._dragging = false;
        }
      };
      stage.addEventListener("pointerup", endPointer);
      stage.addEventListener("pointercancel", endPointer);

      stage.addEventListener("wheel", (e) => {
        e.preventDefault();
        this._zoom = Math.max(0.75, Math.min(1.65, this._zoom + (e.deltaY < 0 ? 0.08 : -0.08)));
        this._applyZoom();
      }, { passive: false });

      // 3D floating tools
      this._el("tool-roof").addEventListener("click", (e) => {
        this._showRoof = !this._showRoof;
        e.currentTarget.classList.toggle("on", this._showRoof);
        if (this._panelHelper) this._panelHelper._hideRoof = !this._showRoof;
        this._renderResidence3d();
      });
      this._el("tool-cams").addEventListener("click", (e) => {
        this._showCams = !this._showCams;
        e.currentTarget.classList.toggle("on", this._showCams);
        if (this._panelHelper) this._panelHelper._house3dShowCameras = this._showCams;
        this._renderResidence3d();
      });
      this._el("tool-wx").addEventListener("click", (e) => {
        this._showWx = !this._showWx;
        e.currentTarget.classList.toggle("on", this._showWx);
        try { window.localStorage.setItem("jarvis_house3d_wx", this._showWx ? "1" : "0"); } catch (_) {}
        this._syncResidence3dWeather();
        this._renderResidence3d();
        this._last3dSig = this._compute3dStateSig();
      });
      const scrubRange = this._el("res-scrub-range");
      if (scrubRange) {
        scrubRange.addEventListener("input", (e) => {
          this._applyWeather3dScrub(parseInt(e.currentTarget.value, 10) || 0);
        });
      }
      const scrubNow = this._el("res-scrub-now");
      if (scrubNow) {
        scrubNow.addEventListener("click", () => {
          const r = this._el("res-scrub-range");
          if (r) r.value = "0";
          this._applyWeather3dScrub(0);
        });
      }
      this._el("tool-orbit").addEventListener("click", (e) => {
        if (this._animFrame) { cancelAnimationFrame(this._animFrame); this._animFrame = null; }
        this._autoOrbit = !this._autoOrbit;
        e.currentTarget.classList.toggle("on", this._autoOrbit);
        if (this._autoOrbit) this._startOrbitLoop();
        else this._stopOrbitLoop();
      });
      this._el("tool-reset").addEventListener("click", () => {
        this._autoOrbit = false;
        this._stopOrbitLoop();
        this._zoom = 1;
        this._floor = "all";
        this._el("tool-orbit").classList.remove("on");
        this._syncFloorButtons();
        this._animateTo(35, 30);
      });

      // Room popover actions
      this._el("pop-close").addEventListener("click", (e) => {
        e.stopPropagation();
        this._closeRoomPopover();
      });
      this._el("pop-toggle").addEventListener("click", (e) => {
        e.stopPropagation();
        this._toggleSelectedRoomLights();
      });

      // Camera tile click -> full-bleed live camera view
      this._el("tile-camera").addEventListener("click", () => {
        const cam = this._cams[this._activeCamIdx];
        if (!cam) return;
        this._openCameraTakeover(
          cam.entity_id,
          `${cam.name} camera`,
          `${cam.name} — live view`,
          "Opened from kiosk camera tile.",
          48,
          false
        );
      });

      // Weather tile click -> quick detail toast
      this._el("tile-weather").addEventListener("click", () => {
        const wx = this._findWeatherEntity();
        if (!wx) return;
        const a = wx.attributes || {};
        const parts = [];
        const hum = finiteNum(a.humidity);
        const wind = finiteNum(a.wind_speed);
        const press = finiteNum(a.pressure);
        if (hum !== null) parts.push(`Humidity ${Math.round(hum)}%`);
        if (wind !== null) parts.push(`Wind ${Math.round(wind)} ${a.wind_speed_unit || "km/h"}`);
        if (press !== null) parts.push(`Pressure ${Math.round(press)} ${a.pressure_unit || "hPa"}`);
        if (parts.length) this._showToast(parts.join(" · "));
      });

      // Quick actions dock
      this._wireTwoTap(
        this._el("act-lockdown"),
        this._el("lockdown-bar"),
        () => this._toggleLockdown(),
        () => {
          this._el("lockdown-lbl").textContent = this._lockdownActive ? "TAP TO DISARM" : "TAP TO ARM";
        },
        () => { this._el("lockdown-lbl").textContent = "LOCKDOWN"; }
      );

      this._wireTwoTap(
        this._el("act-alloff"),
        this._el("alloff-bar"),
        () => this._turnAllLightsOff(),
        () => { this._el("alloff-lbl").textContent = "Tap to confirm"; },
        () => { this._el("alloff-lbl").textContent = "All lights off"; }
      );

      this._el("act-goodnight").addEventListener("click", () => this._runGoodnight());
      this._el("act-away").addEventListener("click", () => this._toggleAwayMode());

      // Push takeover buttons
      this._el("push-dismiss").addEventListener("click", () => this._closePush());
      this._el("push-extend").addEventListener("click", () => {
        this._pushSec += 60;
        this._updatePushCountdown();
        this._showToast("Extended view by 60s");
      });
      this._el("push-unlock").addEventListener("click", () => this._handlePushUnlock());

      // Tap to talk overlay
      this._el("btn-talk").addEventListener("click", () => this._openTalk());
      this._el("talk-close").addEventListener("click", () => this._closeTalk());
      this._el("talk-orb").addEventListener("click", () => this._toggleVoiceListen());
      this._el("talk-overlay").addEventListener("click", (e) => {
        if (e.target === this._el("talk-overlay")) this._closeTalk();
      });
      this.shadowRoot.querySelectorAll(".q-chip[data-cmd]").forEach((ch) => {
        ch.addEventListener("click", () => this._sendTalkCommand(ch.getAttribute("data-cmd")));
      });
      this._el("talk-form").addEventListener("submit", (e) => {
        e.preventDefault();
        const inp = this._el("talk-input");
        const text = (inp && inp.value || "").trim();
        if (text) this._sendTalkCommand(text);
      });
    }

    _wireTwoTap(btnEl, barEl, onConfirm, setPrompt, resetLabels) {
      let armed = false;
      let timer = null;
      const reset = () => {
        if (timer) {
          clearTimeout(timer);
          this._pendingTimeouts.delete(timer);
          timer = null;
        }
        armed = false;
        btnEl.classList.remove("confirming");
        barEl.style.transition = "none";
        barEl.style.width = "0%";
        resetLabels();
      };
      this._twoTapResetters.push(reset);

      btnEl.addEventListener("click", () => {
        if (!armed) {
          armed = true;
          btnEl.classList.add("confirming");
          setPrompt();
          barEl.style.transition = "none";
          barEl.style.width = "100%";
          requestAnimationFrame(() => {
            if (!armed) return;
            barEl.style.transition = "width 4s linear";
            barEl.style.width = "0%";
          });
          timer = this._setTrackedTimeout(reset, 4000);
        } else {
          reset();
          onConfirm();
        }
      });
    }

    _showToast(msg) {
      const el = this._el("k-toast");
      if (!el) return;
      el.textContent = msg;
      el.classList.add("show");
      if (this._toastTimer) clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => {
        this._toastTimer = null;
        el.classList.remove("show");
      }, 2600);
    }

    // ── Header & Clock ────────────────────────────────────────────────────
    _syncHeaderAndStatus() {
      const live = this._liveData;
      const lockdown = this._lockdownActive;
      const intrusion = !!(live && live.intrusion && live.intrusion.active);
      const sleeping = !!(live && live.status && live.status.sleep && live.status.sleep.state === "ASLEEP");

      const frame = this._el("kiosk-frame");
      const pill = this._el("sys-status-pill");
      const dot = this._el("sys-dot");
      const txt = this._el("sys-status-text");
      if (!frame || !pill || !dot || !txt) return;

      frame.classList.toggle("lockdown-active", lockdown || intrusion);
      pill.classList.toggle("lockdown", lockdown || intrusion);
      pill.classList.toggle("sleep", !lockdown && !intrusion && sleeping);

      if (intrusion) {
        dot.style.background = "#ff4d6d";
        dot.style.boxShadow = "0 0 10px #ff4d6d";
        txt.style.color = "#ffb3c0";
        txt.textContent = "Intrusion alert";
      } else if (lockdown) {
        dot.style.background = "#ff4d6d";
        dot.style.boxShadow = "0 0 10px #ff4d6d";
        txt.style.color = "#ffb3c0";
        txt.textContent = "Lockdown active";
      } else if (sleeping) {
        dot.style.background = "#ffb454";
        dot.style.boxShadow = "0 0 10px #ffb454";
        txt.style.color = "#ffd699";
        txt.textContent = "Sleep mode";
      } else {
        dot.style.background = "#00f5a0";
        dot.style.boxShadow = "0 0 10px #00f5a0";
        txt.style.color = "#00f5a0";
        txt.textContent = "Systems nominal";
      }

      const areaTag = this._el("k-area-tag");
      if (areaTag) {
        if (this._areaScope) {
          areaTag.textContent = `${this._areaScope} screen`;
        } else if (live && live.dominant && live.dominant.name && live.dominant.area_id) {
          areaTag.textContent = live.dominant.name;
        } else {
          areaTag.textContent = "Kiosk screen";
        }
      }
    }

    _greetingPrefix(hour) {
      if (hour < 12) return "Good morning";
      if (hour < 17) return "Good afternoon";
      return "Good evening";
    }

    _honorific() {
      const cfg = this._liveData && this._liveData.config;
      if (cfg && Object.prototype.hasOwnProperty.call(cfg, "honorific")) {
        return String(cfg.honorific || "").trim();
      }
      const user = this._hass && this._hass.user && this._hass.user.name;
      return user ? String(user).trim() : "";
    }

    _findNextCalendarEvent() {
      const st = (this._hass && this._hass.states) || {};
      const now = Date.now();
      // A timed event that is still upcoming always beats an all-day one — an
      // appointment at 2pm is more "next"-worthy than a day-long holiday. An
      // all-day event is the fallback headline, shown only when nothing timed is
      // ahead (e.g. a quiet New Year's Eve), and then as "All day", never "00:00".
      let bestTimed = null;
      let bestAllDay = null;
      const atMidnight = (t) => {
        const d = new Date(t);
        return d.getHours() === 0 && d.getMinutes() === 0 && d.getSeconds() === 0;
      };
      Object.keys(st).forEach((eid) => {
        if (!eid.startsWith("calendar.")) return;
        const a = (st[eid] && st[eid].attributes) || {};
        if (!a.message || !a.start_time) return;
        const parsed = Date.parse(String(a.start_time).replace(" ", "T"));
        if (!Number.isFinite(parsed)) return;
        const endParsed = a.end_time ? Date.parse(String(a.end_time).replace(" ", "T")) : NaN;
        // All-day: an explicit `all_day` flag, or a midnight-to-midnight span
        // covering whole days.
        const allDay = a.all_day === true
          || (atMidnight(parsed) && Number.isFinite(endParsed) && atMidnight(endParsed)
              && endParsed - parsed >= 23 * 3600 * 1000);
        const hit = {
          msg: String(a.message),
          start: String(a.start_time),
          ts: parsed,
          allDay: allDay,
        };
        if (allDay) {
          // Ahead until the end of its day, so today's all-day event still
          // qualifies instead of being dropped for starting at midnight.
          const end = Number.isFinite(endParsed) ? endParsed : parsed + 24 * 3600 * 1000;
          if (end <= now) return;
          if (!bestAllDay || parsed < bestAllDay.ts) bestAllDay = hit;
        } else {
          // A timed event in progress is "now", not "next".
          if (parsed <= now) return;
          if (!bestTimed || parsed < bestTimed.ts) bestTimed = hit;
        }
      });
      return bestTimed || bestAllDay;
    }

    _updateClock() {
      const now = new Date();
      const hh = String(now.getHours()).padStart(2, "0");
      const mm = String(now.getMinutes()).padStart(2, "0");
      const minKey = `${hh}:${mm}`;
      // Keep the colon span untouched so its 2s CSS blink animation never resets.
      if (minKey !== this._lastClockMin) {
        this._lastClockMin = minKey;
        const hhEl = this._el("clock-hh");
        const mmEl = this._el("clock-mm");
        if (hhEl) hhEl.textContent = hh;
        if (mmEl) mmEl.textContent = mm;
      }

      const days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
      const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
      const dateStr = `${days[now.getDay()]} · ${now.getDate()} ${months[now.getMonth()]}`;
      const dateEl = this._el("clock-date");
      if (dateEl && dateEl.textContent !== dateStr) dateEl.textContent = dateStr;

      const hon = this._honorific();
      const prefix = this._greetingPrefix(now.getHours());
      const greetStr = hon ? `${prefix}, ${hon}.` : `${prefix}.`;
      const greetEl = this._el("clock-greeting");
      if (greetEl && greetEl.textContent !== greetStr) greetEl.textContent = greetStr;

      const nextTxt = this._el("clock-next-txt");
      const nextTime = this._el("clock-next-time");
      if (nextTxt && nextTime) {
        const ev = this._findNextCalendarEvent();
        const txtVal = ev ? `Next · ${ev.msg}` : (this._mode && this._mode !== "normal" ? `Mode · ${this._mode}` : "Schedule clear");
        const timeVal = ev ? (ev.allDay ? "All day" : ((ev.start.match(/(\d{2}:\d{2})/) || [])[1] || "")) : "";
        if (nextTxt.textContent !== txtVal) nextTxt.textContent = txtVal;
        if (nextTime.textContent !== timeVal) nextTime.textContent = timeVal;
      }
    }

    // ── Live Weather Atmospheric Tile ─────────────────────────────────────
    _findWeatherEntity() {
      const st = (this._hass && this._hass.states) || {};
      const ok = (e) => !!(e && typeof e.state === "string" && !/^(unavailable|unknown|none|)$/i.test(e.state.trim()));
      if (ok(st["weather.home"])) return st["weather.home"];
      if (ok(st["weather.forecast_home"])) return st["weather.forecast_home"];
      const keys = Object.keys(st).filter((k) => k.startsWith("weather.")).sort();
      for (const k of keys) {
        if (ok(st[k])) return st[k];
      }
      return st["weather.home"] || st["weather.forecast_home"] || (keys.length ? st[keys[0]] : null);
    }

    _indoorSummary() {
      const live = this._liveData;
      if (live && live.dominant && live.dominant.temp && live.dominant.temp !== "—") {
        const hum = live.dominant.humidity && live.dominant.humidity !== "—" ? ` · ${live.dominant.humidity}` : "";
        return `In ${live.dominant.temp}${hum}`;
      }
      if (live && Array.isArray(live.areas)) {
        const withTemp = live.areas.find((a) => a.temp && a.temp !== "—");
        if (withTemp) {
          const hum = withTemp.humidity && withTemp.humidity !== "—" ? ` · ${withTemp.humidity}` : "";
          return `In ${withTemp.temp}${hum}`;
        }
      }
      return "In —";
    }

    _applyWeatherTheme(tile, theme) {
      if (this._lastWxTheme === theme) return;
      this._lastWxTheme = theme;
      const spec = WX_THEMES[theme] || WX_THEMES["clear-night"];
      tile.setAttribute("data-wx", theme);
      this._el("wx-fx").innerHTML = spec.fx();
      this._el("wx-icon-mount").innerHTML = spec.icon();
    }

    _syncWeather() {
      this._syncResidence3dWeather();
      const tile = this._el("tile-weather");
      if (!tile) return;
      const indoorEl = this._el("wx-indoor");
      if (indoorEl) indoorEl.textContent = this._indoorSummary();

      const wx = this._findWeatherEntity();
      if (!wx) {
        this._applyWeatherTheme(tile, "clear-night");
        this._el("wx-loc").textContent = "—";
        this._el("wx-temp").textContent = "--°";
        this._el("wx-cond").textContent = "No weather entity";
        this._el("wx-hi-lo").textContent = "";
        this._el("wx-note").textContent = "Add a weather.* entity in HA";
        return;
      }

      const rawCond = String(wx.state || "partlycloudy").toLowerCase();
      const theme = HA_WX_THEME[rawCond] || "partlycloudy";
      this._applyWeatherTheme(tile, theme);

      const a = wx.attributes || {};
      this._el("wx-loc").textContent = String(a.friendly_name || wx.entity_id.split(".")[1] || "Home").replace(/^forecast\s+/i, "");
      this._el("wx-temp").textContent = fmtTemp(a.temperature);
      this._el("wx-cond").textContent = HA_WX_LABEL[rawCond] || (rawCond.charAt(0).toUpperCase() + rawCond.slice(1));

      const metaParts = [];
      const feels = finiteNum(a.apparent_temperature);
      if (feels !== null) metaParts.push(`FEELS ${fmtTemp(feels)}`);

      const fc0 = Array.isArray(a.forecast) && a.forecast[0];
      const fcHi = fc0 ? finiteNum(fc0.temperature) : null;
      const fcLo = fc0 ? finiteNum(fc0.templow) : null;
      let showedHumidityInMeta = false;
      if (fcHi !== null || fcLo !== null) {
        const hi = fcHi !== null ? `H ${fmtTemp(fcHi)}` : "";
        const lo = fcLo !== null ? `L ${fmtTemp(fcLo)}` : "";
        metaParts.push([hi, lo].filter(Boolean).join(" "));
      } else {
        const hum = finiteNum(a.humidity);
        if (hum !== null) {
          metaParts.push(`HUM ${Math.round(hum)}%`);
          showedHumidityInMeta = true;
        }
      }
      this._el("wx-hi-lo").textContent = metaParts.join(" · ");

      const noteParts = [];
      const wind = finiteNum(a.wind_speed);
      if (wind !== null) noteParts.push(`Wind ${Math.round(wind)} ${a.wind_speed_unit || "km/h"}`);
      const hum = finiteNum(a.humidity);
      if (hum !== null && !showedHumidityInMeta) noteParts.push(`Humidity ${Math.round(hum)}%`);
      const press = finiteNum(a.pressure);
      if (press !== null && noteParts.length < 2) noteParts.push(`${Math.round(press)} ${a.pressure_unit || "hPa"}`);
      this._el("wx-note").textContent = noteParts.join(" · ") || HA_WX_LABEL[rawCond] || "Live weather";
    }

    // ── Rotatable 3D Residence Hero ───────────────────────────────────────
    _renderStoreyButtons() {
      const group = this._el("floor-tabs");
      if (!group) return;
      const cfg = (this._liveData && this._liveData.config) || {};
      const floors = [{ key: "all", label: "All" }];
      if (String(cfg.home_stories ?? "1.5") !== "1") floors.push({ key: "2f", label: "2F" });
      floors.push({ key: "1f", label: "1F" });
      if (cfg.has_basement !== false) floors.push({ key: "bsmt", label: "Bsmt" });
      const fp = this._panelHelper && typeof this._panelHelper._getFloorPlan === "function"
        ? this._panelHelper._getFloorPlan()
        : null;
      if (fp && fp.attic && Array.isArray(fp.attic.rooms) && fp.attic.rooms.length) {
        floors.push({ key: "attic", label: "Attic" });
      }
      const sig = floors.map((f) => f.key).join(",");
      if (group.dataset.sig === sig) {
        this._syncFloorButtons();
        return;
      }
      group.dataset.sig = sig;
      group.innerHTML = floors
        .map((f) => `<button class="seg-btn ${this._floor === f.key ? "on" : ""}" data-floor="${f.key}">${f.label}</button>`)
        .join("");
      group.querySelectorAll(".seg-btn[data-floor]").forEach((btn) => {
        btn.addEventListener("click", () => {
          this._floor = btn.getAttribute("data-floor") || "all";
          this._syncFloorButtons();
          this._closeRoomPopover();
          this._renderResidence3d();
        });
      });
    }

    _syncFloorButtons() {
      const group = this._el("floor-tabs");
      if (!group) return;
      group.querySelectorAll(".seg-btn[data-floor]").forEach((btn) => {
        btn.classList.toggle("on", btn.getAttribute("data-floor") === this._floor);
      });
    }

    _renderResidence3d() {
      const mount = this._el("house3d-mount");
      if (!mount) return;
      const readout = this._el("angle-readout");
      if (readout) {
        const deg = ((Math.round(this._theta) % 360) + 360) % 360;
        readout.textContent = `${deg}° · ${Math.round(this._pitch)}°`;
      }
      if (!window.JARVIS3D || !this._panelHelper) return;

      const h = this._panelHelper;
      h._hass = this._hass;
      h._liveData = this._validLiveData();
      h._mmwave = this._mmwave;
      h._currentFloor = this._floor;
      h._hideRoof = !this._showRoof;
      h._house3dShowCameras = this._showCams;

      const floor = h._house3dFloor();
      const spec = h._houseSpec();
      const plan = h._house3dPlan();
      const elements = h._house3dElements();
      const garage = h._house3dGarage();
      const key = floor + "|" + JSON.stringify(spec) + "|" + JSON.stringify(plan) + "|" + JSON.stringify(elements) + "|" + JSON.stringify(garage);
      if (this._boxKey !== key) {
        this._box = window.JARVIS3D.fixedBox({ floor, spec, plan, elements, garage, tilt: true });
        this._boxKey = key;
      }
      if (!this._wx3dCtl) this._syncResidence3dWeather();
      const wxGrade = this._house3dWeatherGrade();
      // Tier 3: sun-position ground shadow (display-only, default on).
      const _wxCfg = (this._liveData && this._liveData.config) || this._config || {};
      const _wxSt = (this._showWx && this._wx3dCtl && this._wx3dCtl.getState) ? this._wx3dCtl.getState() : null;
      const sunShadow = (_wxSt && _wxCfg.weather3d_sun_shadows !== false && window.JARVISWeather3D && typeof window.JARVISWeather3D.computeSunShadow === "function")
        ? window.JARVISWeather3D.computeSunShadow(_wxSt.sample, this._theta) : null;
      mount.innerHTML = window.JARVIS3D.renderSVG({
        theta: this._theta,
        pitch: this._pitch,
        floor,
        lit: h._house3dLit(),
        doors: h._house3dDoors(),
        box: this._box,
        spec,
        plan,
        elements,
        garage,
        openings: h._house3dOpenings(),
        hideRoof: !this._showRoof,
        lights: h._house3dLights(),
        devicePins: null,
        cameraCones: this._showCams ? h._house3dCameraCones(floor) : null,
        weatherGrade: wxGrade,
        sunShadow: sunShadow,
        // NB: the kiosk deliberately does NOT pass outdoorRects. Without them the
        // shared engine places the garage doors on the front-first fallback wall,
        // which is the correct result for a front-driveway house (the common case,
        // and Sam's). Forwarding them would run the name-based driveway rule, which
        // only differs for a plan whose driveway sits on the garage's rear edge —
        // and we can't confirm that from a plan without inspecting it, so we don't
        // risk moving a correct front-facing door to the rear. The main panel does
        // pass them (it needs the rule for rear-driveway plans); see jarvis-panel.js.
      });
      this._applyZoom();
      if (this._wx3dCtl) {
        this._wx3dCtl.setView({ thetaDeg: this._theta });
      }
    }

    _ensureWeather3dStyles() {
      if (!this.shadowRoot || !window.JARVISWeather3D || typeof window.JARVISWeather3D.styles !== "function") return;
      if (this.shadowRoot.getElementById("jwx3d-styles")) return;
      const st = document.createElement("style");
      st.id = "jwx3d-styles";
      st.textContent = window.JARVISWeather3D.styles();
      this.shadowRoot.appendChild(st);
    }

    _syncResidence3dWeather() {
      if (!this.isConnected || !window.JARVISWeather3D || typeof window.JARVISWeather3D.createStageController !== "function") return;
      const stage = this._el("res-stage");
      if (!stage) return;
      this._ensureWeather3dStyles();
      const cfg = (this._liveData && this._liveData.config) || this._config || {};
      const we = Array.isArray(cfg.weather3d_weather_entity) ? cfg.weather3d_weather_entity[0] : cfg.weather3d_weather_entity;
      if (!this._wx3dCtl) {
        this._wx3dCtl = window.JARVISWeather3D.createStageController(stage, {
          enabled: !!this._showWx,
          thetaDeg: this._theta,
          cfg: cfg,
        });
      }
      this._wx3dCtl.update((this._hass && this._hass.states) || {}, {
        thetaDeg: this._theta,
        enabled: !!this._showWx,
        weatherEntity: we || undefined,
        cfg: cfg,
      });
      this._syncWeather3dPause();
      this._refreshWeather3dForecast(cfg);
    }

    // Tier 4: fetch the configured weather entity's hourly forecast (local HA
    // service, no external call) and feed it to the stage controller as scrub
    // frames, then show the scrubber. Throttled to every 15 min per entity.
    _refreshWeather3dForecast(cfg) {
      cfg = cfg || (this._liveData && this._liveData.config) || this._config || {};
      const scrubOn = cfg.weather3d_forecast_scrubber !== false;
      if (!this._showWx || !scrubOn || !this._wx3dCtl || !this._hass || typeof this._hass.callWS !== "function") {
        this._clearWeather3dScrub();
        return;
      }
      const st = this._wx3dCtl.getState && this._wx3dCtl.getState();
      const entityId = (st && st.sample && st.sample.entityId)
        || (Array.isArray(cfg.weather3d_weather_entity) ? cfg.weather3d_weather_entity[0] : cfg.weather3d_weather_entity)
        || null;
      if (!entityId) { this._clearWeather3dScrub(); return; }
      const nowMs = Date.now();
      if (this._wx3dFcEntity === entityId && this._wx3dFcAt && (nowMs - this._wx3dFcAt) < 15 * 60 * 1000) return;
      this._wx3dFcEntity = entityId;
      this._wx3dFcAt = nowMs;
      const states = (this._hass && this._hass.states) || {};
      Promise.resolve(this._hass.callWS({
        type: "call_service",
        domain: "weather",
        service: "get_forecasts",
        service_data: { type: "hourly" },
        target: { entity_id: entityId },
        return_response: true,
      })).then((res) => {
        if (!this._wx3dCtl || typeof window.JARVISWeather3D.normalizeForecastList !== "function") return;
        const resp = (res && res.response) ? res.response : res;
        const payload = (resp && resp[entityId]) ? resp[entityId] : null;
        const list = (payload && Array.isArray(payload.forecast)) ? payload.forecast : [];
        const wEnt = states[entityId];
        const units = (wEnt && wEnt.attributes)
          ? { precipitation_unit: wEnt.attributes.precipitation_unit, wind_speed_unit: wEnt.attributes.wind_speed_unit }
          : {};
        const frames = window.JARVISWeather3D.normalizeForecastList(list, states, { entityId: entityId, units: units, maxFrames: 24 });
        this._wx3dCtl.setForecast(frames);
        this._renderWeather3dScrub(frames);
      }).catch(() => {
        this._wx3dFcAt = 0; // allow a retry on the next sync
        this._clearWeather3dScrub();
      });
    }

    _renderWeather3dScrub(frames) {
      const bar = this._el("res-scrub");
      const range = this._el("res-scrub-range");
      if (!bar || !range) return;
      const stage = this._el("res-stage");
      const n = frames ? frames.length : 0;
      if (!this._showWx || n === 0) { bar.hidden = true; if (stage) stage.classList.remove("scrub-on"); return; }
      range.max = String(n);
      const sc = (this._wx3dCtl && this._wx3dCtl.getScrubState) ? this._wx3dCtl.getScrubState() : { index: 0 };
      range.value = String(Math.min(sc.index || 0, n));
      bar.hidden = false;
      // The scrubber now occupies the bottom-left; lift the angle readout clear.
      if (stage) stage.classList.add("scrub-on");
      this._updateWeather3dScrubLabel();
    }

    _clearWeather3dScrub() {
      const bar = this._el("res-scrub");
      if (bar) bar.hidden = true;
      const stage = this._el("res-stage");
      if (stage) stage.classList.remove("scrub-on");
      if (this._wx3dCtl && this._wx3dCtl.getScrubState && this._wx3dCtl.getScrubState().index !== 0) {
        this._wx3dCtl.setScrubIndex(0);
      }
      this._wx3dFcEntity = null;
    }

    _updateWeather3dScrubLabel() {
      const label = this._el("res-scrub-label");
      if (!label || !this._wx3dCtl || !this._wx3dCtl.getScrubState) return;
      const sc = this._wx3dCtl.getScrubState();
      if (!sc.index || !sc.frame) { label.textContent = "Now"; return; }
      let txt = "+" + sc.index + "h";
      const dt = sc.frame.datetime;
      if (dt) {
        const d = new Date(dt);
        if (!isNaN(d.getTime())) {
          try { txt = d.toLocaleTimeString([], { hour: "numeric" }); } catch (_) {}
        }
      }
      label.textContent = txt;
    }

    _applyWeather3dScrub(idx) {
      if (!this._wx3dCtl || !this._wx3dCtl.setScrubIndex) return;
      this._wx3dCtl.setScrubIndex(idx);
      this._updateWeather3dScrubLabel();
      this._renderResidence3d();
      this._last3dSig = this._compute3dStateSig();
    }

    _syncWeather3dPause() {
      if (!this._wx3dCtl) return;
      const overlayOpen = !!(
        this._el("push-overlay")?.classList.contains("open") ||
        this._el("talk-overlay")?.classList.contains("open")
      );
      this._wx3dCtl.setPaused(overlayOpen);
    }

    _applyZoom() {
      const svg = this.shadowRoot && this.shadowRoot.querySelector("#house3d-mount svg");
      if (!svg) return;
      svg.style.transform = this._zoom !== 1 ? `scale(${this._zoom.toFixed(3)})` : "";
      svg.style.transformOrigin = "50% 50%";
    }

    _animateTo(targetTheta, targetPitch) {
      if (this._animFrame) cancelAnimationFrame(this._animFrame);
      const step = () => {
        const dT = ((targetTheta - this._theta + 540) % 360) - 180;
        const dP = targetPitch - this._pitch;
        if (Math.abs(dT) < 0.6 && Math.abs(dP) < 0.4) {
          this._theta = targetTheta;
          this._pitch = targetPitch;
          this._animFrame = null;
          this._renderResidence3d();
          return;
        }
        this._theta += dT * 0.16;
        this._pitch += dP * 0.16;
        this._renderResidence3d();
        this._animFrame = requestAnimationFrame(step);
      };
      this._animFrame = requestAnimationFrame(step);
    }

    async _openRoomPopover(roomKey) {
      const gen = ++this._popoverGen;
      this._selectedRoom = roomKey;
      let title = roomKey;
      let lights = [];
      if (this._panelHelper && typeof this._panelHelper._roomControls === "function") {
        const ctrl = this._panelHelper._roomControls(roomKey);
        title = ctrl.title || roomKey;
        lights = (ctrl.rows || []).filter((r) => r.eid && r.eid.startsWith("light."));
      }
      if (!lights.length && this._hass && this._liveData && Array.isArray(this._liveData.areas)) {
        const match = this._liveData.areas.find((a) => String(a.name || "").toLowerCase() === String(roomKey).toLowerCase());
        if (match && match.id) {
          try {
            const res = await this._hass.callWS({ type: "jarvis/area_lights", area_id: match.id });
            if (gen !== this._popoverGen || !this.isConnected) return;
            if (res && Array.isArray(res.lights)) {
              title = res.name || match.name;
              lights = res.lights.map((l) => ({ eid: l.entity_id, name: l.name, on: !!l.on }));
            }
          } catch (_) {}
        }
      }
      if (gen !== this._popoverGen || !this.isConnected) return;
      this._selectedRoomLights = lights;
      const onCount = lights.filter((l) => l.on).length;
      this._el("pop-name").textContent = title;
      this._el("pop-sub").textContent = lights.length
        ? `${onCount} of ${lights.length} light${lights.length === 1 ? "" : "s"} ON`
        : "No lights found in room";
      const btn = this._el("pop-toggle");
      btn.style.display = lights.length ? "" : "none";
      btn.textContent = onCount > 0 ? "Turn off" : "Turn on";
      btn.classList.toggle("off", onCount === 0);
      this._el("room-pop").classList.add("show");
      const hint = this._el("res-hint");
      if (hint) hint.classList.add("hidden");
    }

    _closeRoomPopover() {
      this._popoverGen += 1;
      this._selectedRoom = null;
      this._selectedRoomLights = [];
      const pop = this._el("room-pop");
      if (pop) pop.classList.remove("show");
    }

    async _toggleSelectedRoomLights() {
      if (!this._hass || !this._selectedRoomLights.length) return;
      const onLights = this._selectedRoomLights.filter((l) => l.on).map((l) => l.eid);
      const service = onLights.length > 0 ? "turn_off" : "turn_on";
      const ids = onLights.length > 0 ? onLights : this._selectedRoomLights.map((l) => l.eid);
      const roomName = this._el("pop-name").textContent;
      try {
        await this._hass.callService("light", service, { entity_id: ids });
        this._showToast(`${roomName} lights ${service === "turn_off" ? "OFF" : "ON"}`);
        this._closeRoomPopover();
        this._setTrackedTimeout(() => this._fetchAll(), 500);
      } catch (_) {
        this._showToast("Could not toggle lights");
      }
    }

    _isDoorOpen(d) {
      if (d === true) return true;
      if (typeof d === "string") {
        const s = d.toLowerCase();
        return s === "open" || s === "on" || s === "opening" || s === "unlocked";
      }
      if (d && typeof d === "object") {
        if (d.open === true) return true;
        const s = String(d.state || "").toLowerCase();
        return s === "open" || s === "on" || s === "opening" || s === "unlocked";
      }
      return false;
    }

    _syncPresenceAndMetrics() {
      const list = this._el("presence-list");
      const st = (this._hass && this._hass.states) || {};
      const people = Object.keys(st)
        .filter((eid) => eid.startsWith("person."))
        .map((eid) => {
          const s = st[eid];
          const home = s.state === "home";
          const name = (s.attributes && s.attributes.friendly_name) || eid.split(".")[1];
          return { name, home, zone: s.state };
        })
        .sort((a, b) => Number(b.home) - Number(a.home) || a.name.localeCompare(b.name));

      const presSig = people.slice(0, 4).map((p) => `${p.name}:${p.zone}`).join("|");
      if (list && presSig !== this._lastPresenceSig) {
        this._lastPresenceSig = presSig;
        if (!people.length) {
          list.innerHTML = `<span class="p-chip away"><span class="dot" style="background:#566b7d"></span><span>No person trackers</span></span>`;
        } else {
          list.innerHTML = people.slice(0, 4).map((p) => {
            if (p.home) {
              return `<span class="p-chip"><span class="dot" style="background:var(--mint);box-shadow:0 0 8px var(--mint)"></span><span>${this._esc(p.name)} · Home</span></span>`;
            }
            const where = p.zone === "not_home" || p.zone === "unknown" ? "Away" : p.zone;
            return `<span class="p-chip away"><span class="dot" style="background:#566b7d"></span><span>${this._esc(p.name)} · ${this._esc(where)}</span></span>`;
          }).join("");
        }
      }

      // Lit lights count
      let litCount = 0;
      if (this._liveData && Array.isArray(this._liveData.areas)) {
        litCount = this._liveData.areas.reduce((acc, a) => acc + (a.lights_on || 0), 0);
      } else {
        litCount = this._controllableOnLights().length;
      }
      const litEl = this._el("lit-count");
      if (litEl) litEl.textContent = `${litCount} lit`;

      // Perimeter status (door_state.get_door_states returns { slot: "open"|"closed" })
      const perimEl = this._el("perim-status");
      if (perimEl) {
        const doors = (this._liveData && this._liveData.doors) || {};
        const openCount = Object.values(doors).filter((d) => this._isDoorOpen(d)).length;
        if (this._lockdownActive) {
          perimEl.style.color = "#ff8ca1";
          perimEl.textContent = openCount > 0 ? `Lockdown · ${openCount} open` : "Locked";
        } else if (openCount > 0) {
          perimEl.style.color = "#ffb454";
          perimEl.textContent = `${openCount} open`;
        } else {
          perimEl.style.color = "#00f5a0";
          perimEl.textContent = "Secure";
        }
      }

      // Mode label in residence header
      const modeEl = this._el("res-mode-lbl");
      if (modeEl) {
        const hr = new Date().getHours();
        const tod = hr < 12 ? "Morning" : hr < 17 ? "Afternoon" : hr < 22 ? "Evening" : "Night";
        const modeTitle = this._mode && this._mode !== "normal"
          ? this._mode.charAt(0).toUpperCase() + this._mode.slice(1)
          : "Home";
        modeEl.textContent = `${modeTitle} · ${tod}`;
      }
    }

    // ── Live Camera Tile & Shared Feed Escalation (MJPEG -> still -> WS) ──
    _camName(entity) {
      const cfg = (this._liveData && this._liveData.config) || {};
      const custom = (cfg.camera_names || {})[entity];
      if (typeof custom === "string" && custom.trim()) return custom.trim();
      const st = this._hass && this._hass.states && this._hass.states[entity];
      if (st && st.attributes && st.attributes.friendly_name) return String(st.attributes.friendly_name);
      return String(entity).split(".").pop();
    }

    _camSource(entity) {
      const cfg = (this._liveData && this._liveData.config) || {};
      const streamsMap = cfg.camera_streams || {};
      const list = Array.isArray(streamsMap[entity])
        ? streamsMap[entity].filter((s) => s && typeof s === "object" && s.src)
        : [];
      if (list.length) {
        try {
          const saved = JSON.parse(window.localStorage.getItem("jarvis_cam_streams") || "{}");
          if (saved[entity] && list.some((s) => s.src === saved[entity])) return saved[entity];
        } catch (_) {}
        return String(list[0].src);
      }
      const ov = cfg.camera_overrides || {};
      return ov[entity] || entity;
    }

    _camToken(entity) {
      const st = this._hass && this._hass.states && this._hass.states[entity];
      return st && st.attributes ? st.attributes.access_token : null;
    }

    _camStreamUrl(entity, still) {
      const src = this._camSource(entity);
      const tok = this._camToken(src);
      const base = still ? `/api/camera_proxy/${src}` : `/api/camera_proxy_stream/${src}`;
      return tok ? `${base}?token=${encodeURIComponent(tok)}` : base;
    }

    _attachCameraFeed(container, entityId, altText, isPush) {
      this._clearCamFeedTimers(isPush);
      const gen = isPush ? this._pushGen : this._camGen;
      const isCurrent = () => this.isConnected && gen === (isPush ? this._pushGen : this._camGen);

      const oldImg = container.querySelector("img");
      if (oldImg) oldImg.remove();
      const img = document.createElement("img");
      img.alt = altText || entityId;
      container.prepend(img);

      let mode = "stream";
      const clearWd = () => {
        if (isPush && this._pushWatchdog) { clearTimeout(this._pushWatchdog); this._pushWatchdog = null; }
        if (!isPush && this._camWatchdog) { clearTimeout(this._camWatchdog); this._camWatchdog = null; }
      };

      const startStillRefresh = () => {
        const setStill = () => {
          if (!isCurrent()) return;
          const u = this._camStreamUrl(entityId, true);
          img.src = u + (u.includes("?") ? "&" : "?") + "t=" + Date.now();
        };
        setStill();
        const timer = setInterval(setStill, 2500);
        if (isPush) this._pushRefreshTimer = timer;
        else this._camRefreshTimer = timer;
      };

      const startWsSnapshot = () => {
        if (isPush && this._pushRefreshTimer) { clearInterval(this._pushRefreshTimer); this._pushRefreshTimer = null; }
        if (!isPush && this._camRefreshTimer) { clearInterval(this._camRefreshTimer); this._camRefreshTimer = null; }
        const fetchOnce = async () => {
          if (!isCurrent() || !this._hass) return;
          try {
            const res = await this._hass.callWS({ type: "jarvis/camera_snapshot", entity_id: entityId });
            if (isCurrent() && res && res.image) {
              img.src = "data:image/jpeg;base64," + res.image;
            }
          } catch (_) {}
        };
        fetchOnce();
        const timer = setInterval(fetchOnce, 4000);
        if (isPush) this._pushRefreshTimer = timer;
        else this._camRefreshTimer = timer;
      };

      const escalate = () => {
        if (!isCurrent()) return;
        clearWd();
        if (mode === "stream") {
          mode = "still";
          startStillRefresh();
        } else if (mode === "still") {
          mode = "ws";
          startWsSnapshot();
        }
      };

      img.addEventListener("load", () => {
        if (img.naturalWidth > 0) clearWd();
      });
      img.addEventListener("error", escalate);

      // No-frame watchdog: WebRTC-only proxies (e.g., Nest) can hang HTTP 200
      // with zero frames instead of firing `error`.
      const wd = setTimeout(() => {
        if (isCurrent() && mode === "stream" && img.naturalWidth === 0) escalate();
      }, 6000);
      if (isPush) this._pushWatchdog = wd;
      else this._camWatchdog = wd;

      img.src = this._camStreamUrl(entityId, false);
    }

    _syncCameraList() {
      const cfg = (this._liveData && this._liveData.config) || {};
      let list = [];
      if (Array.isArray(cfg.cameras) && cfg.cameras.length) {
        list = cfg.cameras
          .filter((c) => c && c.entity_id && c.enabled !== false)
          .map((c) => ({ entity_id: c.entity_id, name: this._camName(c.entity_id) }));
      } else {
        const st = (this._hass && this._hass.states) || {};
        list = Object.keys(st)
          .filter((k) => k.startsWith("camera."))
          .map((eid) => ({ entity_id: eid, name: this._camName(eid) }));
      }
      this._cams = list;
      if (this._activeCamIdx >= this._cams.length) this._activeCamIdx = 0;

      const dots = this._el("cam-dots");
      if (dots) {
        dots.innerHTML = this._cams.slice(0, 6).map((c, i) =>
          `<button class="cam-dot-btn ${i === this._activeCamIdx ? "on" : ""}" data-cam="${i}" aria-label="${this._esc(c.name)}"></button>`
        ).join("");
        dots.querySelectorAll(".cam-dot-btn").forEach((b) => {
          b.addEventListener("click", (e) => {
            e.stopPropagation();
            this._activeCamIdx = Number(b.getAttribute("data-cam")) || 0;
            this._lastCamKey = "";
            this._renderCameraTile();
          });
        });
      }
    }

    _renderCameraTile() {
      const vp = this._el("cam-viewport");
      if (!vp) return;
      const empty = this._el("cam-empty");
      const nameEl = this._el("cam-name");
      const motEl = this._el("cam-motion");
      const dots = this._el("cam-dots");
      if (dots) {
        dots.querySelectorAll(".cam-dot-btn").forEach((b, i) => b.classList.toggle("on", i === this._activeCamIdx));
      }

      const cam = this._cams[this._activeCamIdx];
      if (!cam) {
        this._clearCamFeedTimers(false);
        this._lastCamKey = "";
        const img = vp.querySelector("img");
        if (img) img.remove();
        if (empty) empty.style.display = "flex";
        if (nameEl) nameEl.textContent = "—";
        if (motEl) motEl.textContent = "No cameras available";
        return;
      }

      if (empty) empty.style.display = "none";
      if (nameEl) nameEl.textContent = cam.name;
      const st = this._hass && this._hass.states && this._hass.states[cam.entity_id];
      if (motEl) {
        const stateStr = st ? String(st.state || "idle") : "live";
        motEl.textContent = stateStr === "recording" ? "Recording" : stateStr === "streaming" ? "Streaming" : "Live · tap to expand";
      }

      const src = this._camSource(cam.entity_id);
      const tok = this._camToken(src) || "";
      const key = `${cam.entity_id}|${src}|${tok}`;
      if (key === this._lastCamKey) return;
      this._lastCamKey = key;
      this._attachCameraFeed(vp, cam.entity_id, cam.name, false);
    }

    // ── Recent Activity Tile ──────────────────────────────────────────────
    _renderActivity() {
      const list = this._el("act-list");
      if (!list) return;
      if (!this._activities.length) {
        list.innerHTML = `<div class="act-row"><span class="dot" style="background:var(--text-3)"></span><div class="act-body"><div class="act-text" style="color:var(--text-3)">No recent activity yet</div><div class="act-time">--:--</div></div></div>`;
        return;
      }
      list.innerHTML = this._activities.slice(0, 4).map((a) => {
        const urg = String(a.urgency || "low").toLowerCase();
        const color = urg === "high" || urg === "critical" ? "#ff4d6d"
          : urg === "medium" || urg === "warn" ? "#ffb454"
          : a.source === "routine" ? "#00f5a0" : "#00e5ff";
        return `<div class="act-row">
          <span class="dot" style="background:${color};box-shadow:0 0 8px ${color}66"></span>
          <div class="act-body">
            <div class="act-text">${this._esc(a.msg || a.tag || "")}</div>
            <div class="act-time">${this._esc(a.ts || "")}</div>
          </div>
        </div>`;
      }).join("");
    }

    _pushLocalActivity(msg, urgency) {
      const now = new Date();
      const ts = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
      this._activities.unshift({ ts, urgency: urgency || "low", msg, source: "kiosk" });
      this._renderActivity();
    }

    // ── Quick Actions Dock ────────────────────────────────────────────────
    _syncDockButtons() {
      const lockdown = this._lockdownActive;
      const lockBtn = this._el("act-lockdown");
      const lockState = this._el("lockdown-state");
      if (lockBtn) lockBtn.classList.toggle("armed", lockdown);
      if (lockState) {
        lockState.textContent = lockdown ? "ARMED" : "OFF";
        lockState.style.color = lockdown ? "#ff8ca1" : "";
      }

      const awayBtn = this._el("act-away");
      if (awayBtn) awayBtn.classList.toggle("active", this._mode === "away");
    }

    async _toggleLockdown() {
      if (!this._hass) return;
      const next = !this._lockdownActive;
      try {
        const res = await this._hass.callWS({ type: "jarvis/set_lockdown", on: next });
        if (res && res.ok === false) {
          this._showToast(res.error || "Lockdown request declined");
          return;
        }
        const nowOn = res && res.lockdown ? !!res.lockdown.active : next;
        this._lockdownActive = nowOn;
        if (this._liveData) this._liveData.lockdown = (res && res.lockdown) || { active: nowOn };
        this._syncHeaderAndStatus();
        this._syncDockButtons();
        this._syncPresenceAndMetrics();
        this._pushLocalActivity(nowOn ? "Lockdown armed from kiosk" : "Lockdown disarmed from kiosk", nowOn ? "high" : "low");
        this._showToast(nowOn ? "Lockdown ARMED" : "Lockdown disarmed");
      } catch (err) {
        const msg = `${(err && err.code) || ""} ${(err && err.message) || err || ""}`;
        this._showToast(/admin|unauthor|forbid/i.test(msg) ? "Admin access required for lockdown" : "Lockdown toggle failed");
      }
    }

    _controllableOnLights() {
      const h = this._hass || {};
      const st = h.states || {};
      const ents = h.entities || {};
      const cfg = (this._liveData && this._liveData.config) || {};
      const excluded = new Set(Array.isArray(cfg.excluded_entities) ? cfg.excluded_entities : []);
      return Object.keys(st).filter((eid) => {
        if (!eid.startsWith("light.") || st[eid].state !== "on") return false;
        if (excluded.has(eid)) return false;
        const reg = ents[eid];
        if (reg && (reg.entity_category || reg.hidden)) return false;
        return true;
      });
    }

    async _turnAllLightsOff() {
      if (!this._hass) return;
      const onLights = this._controllableOnLights();
      if (!onLights.length) {
        this._showToast("All lights are already off");
        return;
      }
      try {
        await this._hass.callService("light", "turn_off", { entity_id: onLights });
        this._pushLocalActivity(`Turned off ${onLights.length} light${onLights.length === 1 ? "" : "s"}`, "low");
        this._showToast("All lights turned off");
        this._setTrackedTimeout(() => this._fetchAll(), 600);
      } catch (_) {
        this._showToast("Could not turn off lights");
      }
    }

    async _runGoodnight() {
      if (!this._hass) return;
      try {
        await this._hass.callService("jarvis", "routine", { name: "goodnight" });
        const gnBtn = this._el("act-goodnight");
        if (gnBtn) {
          gnBtn.classList.add("active");
          this._setTrackedTimeout(() => gnBtn.classList.remove("active"), 4000);
        }
        this._pushLocalActivity("Good night routine started", "low");
        this._showToast("Good night routine started");
      } catch (_) {
        this._showToast("Could not run good night routine");
      }
    }

    async _toggleAwayMode() {
      if (!this._hass) return;
      const next = this._mode === "away" ? "normal" : "away";
      try {
        const res = await this._hass.callWS({ type: "jarvis/mode", action: "set", mode: next, reason: "kiosk" });
        if (res && res.ok === false) {
          this._showToast(res.error || "Mode change declined");
          return;
        }
        const activeMode = res && (res.active || res.mode);
        this._mode = activeMode ? String(activeMode) : next;
        this._syncDockButtons();
        this._syncPresenceAndMetrics();
        this._pushLocalActivity(this._mode === "away" ? "Away mode activated" : "Returned to normal mode", "medium");
        this._showToast(this._mode === "away" ? "Away mode active" : "Normal mode restored");
      } catch (err) {
        const msg = `${(err && err.code) || ""} ${(err && err.message) || err || ""}`;
        this._showToast(/admin|unauthor|forbid/i.test(msg) ? "Admin access required for mode changes" : "Mode change failed");
      }
    }

    // ── M14 Push Takeover (`jarvis_show_on_screen`) ───────────────────────
    _areaAliases(raw) {
      const n = normArea(raw);
      const set = new Set();
      if (!n) return set;
      set.add(n);
      const areas = (this._hass && this._hass.areas) || {};
      Object.keys(areas).forEach((aid) => {
        const a = areas[aid];
        const aidNorm = normArea(aid);
        const nameNorm = normArea(a && a.name);
        if (n === aidNorm || n === nameNorm) {
          if (aidNorm) set.add(aidNorm);
          if (nameNorm) set.add(nameNorm);
        }
      });
      return set;
    }

    _matchesAreaScope(targetArea) {
      if (!this._areaScope) return true;
      const tgtAliases = this._areaAliases(targetArea);
      if (!tgtAliases.size) return true;
      const scopeAliases = this._areaAliases(this._areaScope);
      for (const a of scopeAliases) {
        if (tgtAliases.has(a)) return true;
      }
      return false;
    }

    _areaDisplayName(raw) {
      if (!raw) return "";
      const areas = (this._hass && this._hass.areas) || {};
      if (areas[raw] && areas[raw].name) return String(areas[raw].name);
      const n = normArea(raw);
      for (const aid of Object.keys(areas)) {
        if (normArea(aid) === n && areas[aid] && areas[aid].name) return String(areas[aid].name);
      }
      return String(raw);
    }

    _onPushEvent(data) {
      const targetArea = data.screen_area || data.area || "";
      if (!this._matchesAreaScope(targetArea)) return;
      const content = String(data.content || "").toLowerCase();
      const duration = Number(data.duration) > 0 ? Math.round(Number(data.duration)) : 48;
      const areaLabel = this._areaDisplayName(targetArea);

      if (content === "camera" && data.camera_entity) {
        const camName = this._camName(data.camera_entity);
        this._openCameraTakeover(
          data.camera_entity,
          `${camName} camera`,
          data.headline || `${camName} — live view`,
          data.subtitle || "JARVIS brought this camera up for you.",
          duration,
          true,
          areaLabel
        );
        return;
      }

      const path = safeDashboardPath(data.path);
      if (path) {
        this._openDashboardTakeover(content, path, duration, areaLabel);
      }
    }

    _entityAreaId(eid) {
      const h = this._hass || {};
      const en = (h.entities && h.entities[eid]) || {};
      if (en.area_id) return en.area_id;
      const dev = en.device_id && h.devices && h.devices[en.device_id];
      return (dev && dev.area_id) || null;
    }

    _findRelevantLock(cameraEntity) {
      const st = (this._hass && this._hass.states) || {};
      const locks = Object.keys(st).filter((k) => {
        if (!k.startsWith("lock.")) return false;
        const s = st[k] && st[k].state;
        return s === "locked" || s === "unlocked";
      });
      if (!locks.length) return null;

      // 1. Prefer a lock in the exact same HA area as the camera.
      const camArea = this._entityAreaId(cameraEntity);
      if (camArea) {
        const sameArea = locks.find((l) => this._entityAreaId(l) === camArea);
        if (sameArea) return sameArea;
      }

      // 2. Otherwise require a distinctive (non-generic) location token match.
      const camTail = String(cameraEntity || "").split(".")[1] || "";
      const camTokens = camTail.split("_").filter((w) => w.length > 2 && !GENERIC_LOCK_WORDS.has(w));
      if (!camTokens.length) return null;
      return locks.find((l) => {
        const lockTokens = (l.split(".")[1] || "").split("_").filter((w) => w.length > 2 && !GENERIC_LOCK_WORDS.has(w));
        return camTokens.some((w) => lockTokens.includes(w));
      }) || null;
    }

    _openCameraTakeover(cameraEntity, source, headline, sub, seconds, isM14Push, pushAreaLabel) {
      this._closeTalk();
      this._clearPushTimers();

      const overlay = this._el("push-overlay");
      overlay.classList.remove("dashboard-mode");
      const bg = this._el("push-bg-mount");
      bg.innerHTML = "";
      this._attachCameraFeed(bg, cameraEntity, source, true);

      this._el("push-kind-lbl").textContent = isM14Push ? "Showing now · M14 push" : "Live camera view";
      const areaLbl = this._el("push-area-lbl");
      if (areaLbl) {
        areaLbl.textContent = pushAreaLabel
          ? `${pushAreaLabel} screen`
          : (this._areaScope ? `${this._areaScope} screen` : "Kiosk screen");
      }
      this._el("push-badge").textContent = "Live";
      this._el("push-source").textContent = source;
      this._el("push-headline").textContent = headline;
      this._el("push-sub").textContent = sub || "";

      // Show lock control ONLY for a specifically matched, available lock, labeled with its name.
      const lockEid = this._findRelevantLock(cameraEntity);
      this._pushLockEntity = lockEid;
      this._pushUnlockArmed = false;
      const unlockBtn = this._el("push-unlock");
      if (lockEid) {
        const st = this._hass && this._hass.states && this._hass.states[lockEid];
        const friendly = (st && st.attributes && st.attributes.friendly_name) || lockEid.split(".")[1].replace(/_/g, " ");
        this._pushLockName = friendly;
        unlockBtn.style.display = "";
        unlockBtn.classList.remove("confirming");
        unlockBtn.textContent = st && st.state === "locked" ? `Unlock ${friendly}` : `Lock ${friendly}`;
      } else {
        this._pushLockName = "";
        unlockBtn.style.display = "none";
      }

      this._startPushCountdown(seconds || 48);
      overlay.classList.add("open");
      this._syncWeather3dPause();
    }

    _openDashboardTakeover(content, path, seconds, pushAreaLabel) {
      this._closeTalk();
      this._clearPushTimers();
      this._pushLockEntity = null;
      this._pushLockName = "";

      const overlay = this._el("push-overlay");
      overlay.classList.add("dashboard-mode");
      const bg = this._el("push-bg-mount");
      bg.innerHTML = "";
      const iframe = document.createElement("iframe");
      iframe.src = path;
      iframe.title = `JARVIS ${content || "dashboard"} view`;
      bg.appendChild(iframe);

      const title = content ? content.charAt(0).toUpperCase() + content.slice(1) : "Dashboard";
      this._el("push-kind-lbl").textContent = "Showing now · M14 push";
      const areaLbl = this._el("push-area-lbl");
      if (areaLbl) {
        areaLbl.textContent = pushAreaLabel
          ? `${pushAreaLabel} screen`
          : (this._areaScope ? `${this._areaScope} screen` : "Kiosk screen");
      }
      this._el("push-badge").textContent = title;
      this._el("push-source").textContent = path;
      this._el("push-headline").textContent = title;
      this._el("push-sub").textContent = "JARVIS opened this view for you.";
      this._el("push-unlock").style.display = "none";

      this._startPushCountdown(seconds || 60);
      overlay.classList.add("open");
      this._syncWeather3dPause();
    }

    _startPushCountdown(seconds) {
      this._pushSec = seconds;
      this._updatePushCountdown();
      this._pushTimer = setInterval(() => {
        this._pushSec -= 1;
        if (this._pushSec <= 0) this._closePush();
        else this._updatePushCountdown();
      }, 1000);
    }

    _updatePushCountdown() {
      const el = this._el("push-countdown");
      if (!el) return;
      const m = Math.floor(this._pushSec / 60);
      const s = String(this._pushSec % 60).padStart(2, "0");
      el.textContent = `Back to home ${m}:${s}`;
    }

    _clearPushTimers() {
      if (this._pushTimer) { clearInterval(this._pushTimer); this._pushTimer = null; }
      this._clearCamFeedTimers(true);
      if (this._pushUnlockTimer) { clearTimeout(this._pushUnlockTimer); this._pushUnlockTimer = null; }
    }

    _closePush() {
      this._clearPushTimers();
      this._pushUnlockArmed = false;
      const overlay = this._el("push-overlay");
      if (overlay) overlay.classList.remove("open", "dashboard-mode");
      const bg = this._el("push-bg-mount");
      if (bg) bg.innerHTML = "";
      this._syncWeather3dPause();
    }

    async _handlePushUnlock() {
      if (!this._hass || !this._pushLockEntity) return;
      const btn = this._el("push-unlock");
      const st = this._hass.states && this._hass.states[this._pushLockEntity];
      // Fail closed: never call unlock when state is missing/unknown/unavailable.
      if (!st || (st.state !== "locked" && st.state !== "unlocked")) {
        this._showToast("Lock state unavailable");
        return;
      }
      const isLocked = st.state === "locked";
      const label = this._pushLockName || "door";
      if (isLocked && !this._pushUnlockArmed) {
        this._pushUnlockArmed = true;
        btn.classList.add("confirming");
        btn.textContent = `Tap to confirm: Unlock ${label}`;
        this._pushUnlockTimer = setTimeout(() => {
          this._pushUnlockTimer = null;
          this._pushUnlockArmed = false;
          btn.classList.remove("confirming");
          btn.textContent = `Unlock ${label}`;
        }, 4000);
        return;
      }
      if (this._pushUnlockTimer) { clearTimeout(this._pushUnlockTimer); this._pushUnlockTimer = null; }
      this._pushUnlockArmed = false;
      btn.classList.remove("confirming");
      const svc = isLocked ? "unlock" : "lock";
      try {
        await this._hass.callService("lock", svc, { entity_id: this._pushLockEntity });
        btn.textContent = isLocked ? `Lock ${label}` : `Unlock ${label}`;
        this._pushLocalActivity(`${svc === "unlock" ? "Unlocked" : "Locked"} ${label}`, "medium");
        this._showToast(svc === "unlock" ? `${label} unlocked` : `${label} locked`);
      } catch (_) {
        this._showToast("Lock action failed");
      }
    }

    // ── Tap to Talk Overlay (Web Speech on HTTPS, LAN text fallback) ──────
    _speechCtor() {
      if (typeof window === "undefined") return null;
      return window.SpeechRecognition || window.webkitSpeechRecognition || null;
    }

    _canVoice() {
      return !!(window.isSecureContext && this._speechCtor());
    }

    _jarvisAgentId() {
      const st = (this._hass && this._hass.states) || {};
      if (st["conversation.jarvis"]) return "conversation.jarvis";
      for (const id of Object.keys(st)) {
        if (!id.startsWith("conversation.")) continue;
        const fn = String((st[id].attributes && st[id].attributes.friendly_name) || "").toLowerCase();
        if (id.includes("jarvis") || fn.includes("jarvis")) return id;
      }
      return null;
    }

    _openTalk() {
      const ov = this._el("talk-overlay");
      if (!ov) return;
      ov.classList.add("open");
      this._syncWeather3dPause();
      const hon = this._honorific();
      const reply = this._el("talk-reply");
      if (reply && !this._convId) {
        const prefix = this._greetingPrefix(new Date().getHours());
        reply.textContent = hon ? `${prefix}, ${hon}. What can I help with?` : `${prefix}. What can I help with?`;
      }
      if (this._canVoice()) {
        this._startRecognition();
      } else {
        this._setTalkHeader("Ask JARVIS", "LAN text mode (HTTPS needed for mic) · tap or type below", false);
        const inp = this._el("talk-input");
        if (inp) this._setTrackedTimeout(() => inp.focus(), 80);
      }
    }

    _closeTalk() {
      this._stopRecognition();
      const ov = this._el("talk-overlay");
      if (ov) ov.classList.remove("open");
      this._syncWeather3dPause();
    }

    _setTalkHeader(title, sub, activeOrb) {
      const t = this._el("talk-title");
      const s = this._el("talk-mode-sub");
      const orb = this._el("talk-orb");
      if (t) t.textContent = title;
      if (s) s.textContent = sub;
      if (orb) orb.classList.toggle("idle", !activeOrb);
    }

    _toggleVoiceListen() {
      if (!this._canVoice()) {
        this._showToast("Browser mic requires HTTPS — type or tap a chip below");
        const inp = this._el("talk-input");
        if (inp) inp.focus();
        return;
      }
      if (this._listening) this._stopRecognition();
      else this._startRecognition();
    }

    _startRecognition() {
      const Ctor = this._speechCtor();
      if (!Ctor) return;
      this._stopRecognition();
      try {
        const rec = new Ctor();
        rec.lang = (this._hass && this._hass.language) || "en-US";
        rec.interimResults = true;
        rec.maxAlternatives = 1;
        rec.onstart = () => {
          if (this._recognition !== rec) return;
          this._listening = true;
          this._setTalkHeader("Listening…", "Voice active (HTTPS) · or tap/type below", true);
        };
        rec.onresult = (ev) => {
          if (this._recognition !== rec) return;
          let interim = "";
          let finalTxt = "";
          for (let i = ev.resultIndex; i < ev.results.length; i++) {
            const tr = ev.results[i][0] ? ev.results[i][0].transcript : "";
            if (ev.results[i].isFinal) finalTxt += tr;
            else interim += tr;
          }
          const inp = this._el("talk-input");
          if (inp) inp.value = (finalTxt || interim).trim();
          if (finalTxt.trim()) {
            this._stopRecognition();
            this._sendTalkCommand(finalTxt.trim());
          }
        };
        rec.onerror = () => {
          if (this._recognition !== rec || this._talkBusy) return;
          this._listening = false;
          this._setTalkHeader("Ask JARVIS", "Mic paused — tap orb to retry, or type below", false);
        };
        rec.onend = () => {
          if (this._recognition !== rec || this._talkBusy) return;
          this._listening = false;
          this._setTalkHeader("Ask JARVIS", "Tap orb to speak again, or type below", false);
        };
        this._recognition = rec;
        rec.start();
      } catch (_) {
        this._setTalkHeader("Ask JARVIS", "Voice unavailable · tap a prompt or type below", false);
      }
    }

    _stopRecognition() {
      this._listening = false;
      const rec = this._recognition;
      this._recognition = null;
      if (rec) {
        rec.onstart = rec.onresult = rec.onerror = rec.onend = null;
        try { rec.abort(); } catch (_) {}
      }
    }

    async _sendTalkCommand(text) {
      const clean = String(text || "").trim();
      if (!clean || !this._hass || this._talkBusy) return;
      this._stopRecognition();
      this._talkBusy = true;
      const inp = this._el("talk-input");
      const sendBtn = this._el("talk-send");
      const replyEl = this._el("talk-reply");
      if (inp) inp.value = "";
      if (sendBtn) sendBtn.disabled = true;
      if (replyEl) replyEl.textContent = `“${clean}” — thinking…`;
      this._setTalkHeader("Thinking…", "Sending to JARVIS", true);

      try {
        const payload = {
          type: "conversation/process",
          text: clean,
          language: this._hass.language || undefined,
        };
        const agent = this._jarvisAgentId();
        if (agent) payload.agent_id = agent;
        if (this._convId) payload.conversation_id = this._convId;
        const res = await this._hass.callWS(payload);
        if (res && res.conversation_id) this._convId = res.conversation_id;
        const spoken = (res && res.response && res.response.speech && res.response.speech.plain && res.response.speech.plain.speech)
          || "Done.";
        if (replyEl) replyEl.textContent = spoken;
        this._pushLocalActivity(`Voice: ${clean}`, "low");
      } catch (err) {
        if (replyEl) replyEl.textContent = "Couldn't reach JARVIS — " + ((err && err.message) || String(err));
      } finally {
        this._talkBusy = false;
        if (sendBtn) sendBtn.disabled = false;
        this._setTalkHeader(
          "Ask JARVIS",
          this._canVoice() ? "Tap orb to speak again, or type below" : "LAN text mode · tap a prompt or type below",
          false
        );
      }
    }
  }

  if (!customElements.get("jarvis-kiosk")) {
    customElements.define("jarvis-kiosk", JarvisKiosk);
  }
  if (typeof window !== "undefined") {
    window.JarvisKiosk = JarvisKiosk;
  }
})();
