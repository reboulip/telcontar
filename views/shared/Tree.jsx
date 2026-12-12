import { rowsOf } from "./tree.js";

export function Tree({ id, paths }) {
  return (
    <ul class="tree" data-testid={id}>
      {rowsOf(paths).map((row) => (
        <li
          key={row.path}
          data-kind={row.dir ? "dir" : "file"}
          style={{ marginLeft: `${row.depth * 14}px` }}
        >
          {row.name}
        </li>
      ))}
    </ul>
  );
}
