import { rowsOf } from "./tree.js";

// With `onMove`, a dragged operation can be dropped on a folder: onMove(payload, folder).
export function Tree({ id, paths, onMove }) {
  const drop = (folder) =>
    onMove && {
      onDragOver: (event) => event.preventDefault(),
      onDrop: (event) => {
        event.preventDefault();
        onMove(event.dataTransfer.getData("text/plain"), folder);
      },
    };
  return (
    <ul class="tree" data-testid={id}>
      {rowsOf(paths).map((row) => (
        <li
          key={row.path}
          data-kind={row.dir ? "dir" : "file"}
          data-testid={`${id}:${row.path}`}
          style={{ marginLeft: `${row.depth * 14}px` }}
          {...(row.dir ? drop(row.path) : {})}
        >
          {row.name}
        </li>
      ))}
    </ul>
  );
}
