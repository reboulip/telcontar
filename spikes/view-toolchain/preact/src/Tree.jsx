import { flatten } from "../../shared/tree.js";

// With onMove, files can be dragged onto folders.
export function Tree({ id, tree, onMove }) {
  const drag = (path) => (event) => event.dataTransfer.setData("text/plain", path);
  const over = (event) => {
    event.preventDefault();
    event.currentTarget.classList.add("over");
  };
  const leave = (event) => event.currentTarget.classList.remove("over");
  const drop = (dir) => (event) => {
    event.preventDefault();
    leave(event);
    onMove(event.dataTransfer.getData("text/plain"), dir);
  };
  return (
    <ul class="tree" data-testid={id}>
      {flatten(tree).map((row) => {
        const isDir = row.type === "dir";
        return (
          <li
            key={row.path}
            data-path={row.path}
            data-kind={row.type}
            style={{ marginLeft: `${row.depth * 14}px` }}
            draggable={onMove && !isDir ? true : undefined}
            onDragStart={onMove && !isDir ? drag(row.path) : undefined}
            onDragOver={onMove && isDir ? over : undefined}
            onDragLeave={onMove && isDir ? leave : undefined}
            onDrop={onMove && isDir ? drop(row.path) : undefined}
          >
            {row.name}
          </li>
        );
      })}
    </ul>
  );
}
