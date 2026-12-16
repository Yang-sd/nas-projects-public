# T-061 to T-063 outline tree

`outline.py` implements an in-memory four-level Book → Volume → Chapter → Scene
tree. Each node carries goal/conflict/turn/result/information/emotion fields
plus scene POV, location, time, characters and ending hook. Parent types,
sibling order, status transitions and progress are validated; locked nodes
cannot be edited through the status API.

This model is tested in isolation but is not imported by the active service and
has no project CRUD API or persistence integration. The product's AI outline
flow stores its accepted result as the project's outline JSON; that data is not
currently read or written through `OutlineTree`. Drag-and-drop editing and
end-to-end workflow validation remain open.
