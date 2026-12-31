import { useEffect, useState } from "preact/hooks";
import { loading } from "./i18n.js";
import { SMALL_TREE, TREE } from "./logo.js";

export function Emblem({ size = 30 }) {
  const tree = size < 48 ? SMALL_TREE : TREE;
  return (
    <svg class="emblem" viewBox="0 0 64 64" width={size} height={size} aria-hidden="true">
      <path class="wood" stroke-width={tree.width} d={tree.wood} />
      <path class="leaves" d={tree.leaves} />
      <g class="stars">
        {tree.stars.map((star, n) => (
          <path key={star} style={`--n: ${n}`} d={star} />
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
