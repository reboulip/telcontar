import { useEffect, useState } from "preact/hooks";
import { loading } from "./i18n.js";

const STARS = [[8, 12], [17, 8], [26, 5], [32, 3.5], [38, 5], [47, 8], [56, 12]];

// The White Tree of 1.x (host/web/theme.py, LOGO_SVG): silver wood, seven gold stars.
export function Emblem({ size = 30 }) {
  return (
    <svg class="emblem" viewBox="0 0 64 64" width={size} height={size} aria-hidden="true">
      <g class="wood">
        <path d="M32,52 L32,30" />
        <path d="M32,30 L22,20 M22,20 L16,13 M22,20 L26,11" />
        <path d="M32,30 L42,20 M42,20 L48,13 M42,20 L38,11" />
        <path d="M32,52 L32,56 M32,56 L24,60 M32,56 L40,60 M32,56 L28,60 M32,56 L36,60" />
      </g>
      <g class="stars">
        {STARS.map(([x, y], n) => (
          <path key={x} style={`--n: ${n}`} d={`M${x},${y - 2.2} l2.2,2.2 l-2.2,2.2 l-2.2,-2.2 z`} />
        ))}
      </g>
    </svg>
  );
}

export const Star = () => (
  <svg class="star" viewBox="0 0 12 12" aria-hidden="true">
    <path d="M6,0 L12,6 L6,12 L0,6 z" />
  </svg>
);

// A view before its data: it reads, or it says why it cannot.
export function Waiting({ message }) {
  const [long, setLong] = useState(false); // a wait that lasts says so
  useEffect(() => {
    const timer = setTimeout(() => setLong(true), 2000);
    return () => clearTimeout(timer);
  }, []);
  if (message)
    return (
      <p class="notice" role="alert" data-testid="result">
        {message}
      </p>
    );
  return (
    <div class="waiting">
      <Emblem size={72} />
      <p data-testid="result">{loading(long)}</p>
    </div>
  );
}

export const folderOf = (path) => path.split("/").slice(0, -1).join("/");
export const nameOf = (path) => path.split("/").at(-1);

// A long file name breaks after an underscore, not in the middle of a word.
export const soft = (name) => name.split(/(?<=_)/).flatMap((part, i) => (i ? [<wbr key={i} />, part] : [part]));

export function Path({ path }) {
  const folder = folderOf(path);
  return (
    <bdi class="doc">
      {folder && <span class="dir">{folder}/</span>}
      {soft(nameOf(path))}
    </bdi>
  );
}
