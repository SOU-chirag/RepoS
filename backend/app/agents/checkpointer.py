"""LangGraph checkpointer that keeps the workflow state in MongoDB (works with mongomock too).

LangGraph calls `put` after every step of the graph and `put_writes` for the results of individual nodes; when a run is
resumed (after a human approval, a failure, or a server restart) it reads the newest checkpoint back with `get_tuple`.
The layout mirrors LangGraph's own in-memory saver:

    agent_checkpoints          one document per checkpoint (serialised checkpoint + metadata, parent pointer)
    agent_checkpoint_blobs     channel values, stored once per (channel, version)
    agent_checkpoint_writes    pending writes of the tasks of a step (also how an `interrupt` is remembered)

`thread_id` is always the id of the agent run, so deleting a run deletes its checkpoints.
"""
from typing import Any, Iterator, Optional, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (WRITES_IDX_MAP, BaseCheckpointSaver, ChannelVersions, Checkpoint, CheckpointMetadata,
                                       CheckpointTuple, get_checkpoint_id, get_checkpoint_metadata)
try:
    from langgraph.checkpoint.base import writes_sort_key
except ImportError:
    def writes_sort_key(path, task, index):
        return (path, task, index)


def _bin(typed: tuple) -> dict:
    return {"type": typed[0], "data": bytes(typed[1])}


def _typed(doc: dict) -> tuple:
    return (doc["type"], bytes(doc["data"]))


class MongoCheckpointSaver(BaseCheckpointSaver[str]):
    def __init__(self, db, *, serde=None):
        super().__init__(serde=serde)
        self.checkpoints = db.agent_checkpoints
        self.blobs = db.agent_checkpoint_blobs
        self.writes = db.agent_checkpoint_writes

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _cid(thread_id, ns, checkpoint_id) -> str:
        return f"{thread_id}|{ns}|{checkpoint_id}"

    def _load_blobs(self, thread_id: str, ns: str, versions: ChannelVersions) -> dict:
        values = {}
        for channel, version in versions.items():
            doc = self.blobs.find_one({"_id": f"{thread_id}|{ns}|{channel}|{version}"})
            if doc is None or doc["type"] == "empty":
                continue
            values[channel] = self.serde.loads_typed(_typed(doc))
        return values

    def _pending(self, thread_id: str, ns: str, checkpoint_id: str) -> list:
        rows = list(self.writes.find({"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": checkpoint_id}))
        rows.sort(key=lambda r: writes_sort_key(r.get("task_path", ""), r["task_id"], r["idx"]))
        return [(r["task_id"], r["channel"], self.serde.loads_typed(_typed(r))) for r in rows]

    def _tuple(self, doc: dict, config: Optional[RunnableConfig] = None) -> CheckpointTuple:
        thread_id, ns, cid = doc["thread_id"], doc["checkpoint_ns"], doc["checkpoint_id"]
        checkpoint = self.serde.loads_typed(_typed(doc["checkpoint"]))
        parent = doc.get("parent_checkpoint_id")
        return CheckpointTuple(
            config=config or {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": cid}},
            checkpoint={**checkpoint, "channel_values": self._load_blobs(thread_id, ns, checkpoint["channel_versions"])},
            metadata=self.serde.loads_typed(_typed(doc["metadata"])),
            pending_writes=self._pending(thread_id, ns, cid),
            parent_config=({"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": parent}} if parent else None))

    # ------------------------------------------------------------ reading
    def get_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        thread_id = config["configurable"]["thread_id"]
        ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)
        if checkpoint_id:
            doc = self.checkpoints.find_one({"_id": self._cid(thread_id, ns, checkpoint_id)})
            return self._tuple(doc, config) if doc else None
        docs = list(self.checkpoints.find({"thread_id": thread_id, "checkpoint_ns": ns}).sort("checkpoint_id", -1).limit(1))
        return self._tuple(docs[0]) if docs else None

    def list(self, config: Optional[RunnableConfig], *, filter: Optional[dict] = None, before: Optional[RunnableConfig] = None,
             limit: Optional[int] = None) -> Iterator[CheckpointTuple]:
        query: dict = {}
        if config:
            query["thread_id"] = config["configurable"]["thread_id"]
            if config["configurable"].get("checkpoint_ns") is not None:
                query["checkpoint_ns"] = config["configurable"]["checkpoint_ns"]
            if get_checkpoint_id(config):
                query["checkpoint_id"] = get_checkpoint_id(config)
        before_id = get_checkpoint_id(before) if before else None
        if before_id:
            query["checkpoint_id"] = {**(query["checkpoint_id"] if isinstance(query.get("checkpoint_id"), dict) else {}), "$lt": before_id}
        count = 0
        for doc in self.checkpoints.find(query).sort("checkpoint_id", -1):
            metadata = self.serde.loads_typed(_typed(doc["metadata"]))
            if filter and not all(metadata.get(k) == v for k, v in filter.items()):
                continue
            if limit is not None and count >= limit:
                break
            count += 1
            yield self._tuple(doc)

    # ------------------------------------------------------------ writing
    def put(self, config: RunnableConfig, checkpoint: Checkpoint, metadata: CheckpointMetadata,
            new_versions: ChannelVersions) -> RunnableConfig:
        thread_id = config["configurable"]["thread_id"]
        ns = config["configurable"]["checkpoint_ns"]
        stored = checkpoint.copy()
        values: dict = stored.pop("channel_values")                       # type: ignore[misc]
        for channel, version in new_versions.items():
            typed = self.serde.dumps_typed(values[channel]) if channel in values else ("empty", b"")
            self.blobs.replace_one({"_id": f"{thread_id}|{ns}|{channel}|{version}"},
                                   {"_id": f"{thread_id}|{ns}|{channel}|{version}", "thread_id": thread_id, **_bin(typed)}, upsert=True)
        doc = {"_id": self._cid(thread_id, ns, checkpoint["id"]), "thread_id": thread_id, "checkpoint_ns": ns,
               "checkpoint_id": checkpoint["id"], "parent_checkpoint_id": config["configurable"].get("checkpoint_id"),
               "checkpoint": _bin(self.serde.dumps_typed(stored)),
               "metadata": _bin(self.serde.dumps_typed(get_checkpoint_metadata(config, metadata)))}
        self.checkpoints.replace_one({"_id": doc["_id"]}, doc, upsert=True)
        return {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": checkpoint["id"]}}

    def put_writes(self, config: RunnableConfig, writes: Sequence[tuple], task_id: str, task_path: str = "") -> None:
        thread_id = config["configurable"]["thread_id"]
        ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"]["checkpoint_id"]
        for idx, (channel, value) in enumerate(writes):
            idx = WRITES_IDX_MAP.get(channel, idx)
            _id = f"{thread_id}|{ns}|{checkpoint_id}|{task_id}|{idx}"
            if idx >= 0 and self.writes.find_one({"_id": _id}, {"_id": 1}):
                continue                                                   # ordinary writes are never overwritten
            self.writes.replace_one({"_id": _id}, {"_id": _id, "thread_id": thread_id, "checkpoint_ns": ns,
                                                   "checkpoint_id": checkpoint_id, "task_id": task_id, "task_path": task_path,
                                                   "idx": idx, "channel": channel, **_bin(self.serde.dumps_typed(value))}, upsert=True)

    def delete_thread(self, thread_id: str) -> None:
        for collection in (self.checkpoints, self.blobs, self.writes):
            collection.delete_many({"thread_id": thread_id})

