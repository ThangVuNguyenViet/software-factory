// Shows the part of a picture that starts at (x, y) and is w wide, in its own pixels, across a frame that many pixels wide.
// shots: [time, x, y, w, seconds to glide there]; without seconds it cuts there.
function cam(tl, el, frame, shots) {
  const at = (x, y, w) => ({ x: -x * frame / w, y: -y * frame / w, scale: frame / w });
  for (const [t, x, y, w, seconds] of shots) seconds ? tl.to(el, { ...at(x, y, w), duration: seconds, ease: 'power2.inOut' }, t) : tl.set(el, at(x, y, w), t);
}
