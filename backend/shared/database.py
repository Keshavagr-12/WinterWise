"""Authoritative repository abstraction: LocalDynamoRepository + AwsDynamoRepository."""

from __future__ import annotations

import copy
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from backend.shared.config import get_settings
from backend.shared.errors import ConflictError


class ConditionalCheckFailedError(ConflictError):
    """Raised when a DynamoDB ConditionExpression fails."""

    def __init__(self, message: str = "Conditional write failed") -> None:
        super().__init__(message=message, code="CONDITIONAL_CHECK_FAILED")


class TransactionCanceledDomainError(ConflictError):
    """Raised when TransactWriteItems fails with cancellation reasons."""

    def __init__(self, message: str, reasons: list[str] | None = None) -> None:
        super().__init__(message=message, code="TRANSACTION_CANCELED")
        self.reasons = reasons or []


@dataclass
class TxOperation:
    """Single item operation inside an atomic DynamoDB transaction."""

    op: str  # Put | Update | ConditionCheck | Delete
    pk: str
    sk: str
    item: dict[str, Any] | None = None
    updates: dict[str, Any] | None = None
    removes: list[str] | None = None
    condition: callable | None = None  # Local evaluator(current_item_or_none) -> bool
    condition_expression: str | None = None
    expr_attr_names: dict[str, str] | None = None
    expr_attr_values: dict[str, Any] | None = None


class Repository(ABC):
    """Abstract single-table persistence interface."""

    @abstractmethod
    def get_item(self, pk: str, sk: str, consistent_read: bool = False) -> dict[str, Any] | None:
        raise NotImplementedError

    @abstractmethod
    def put_item(
        self,
        item: dict[str, Any],
        condition_fn: callable | None = None,
        condition_expression: str | None = None,
        expr_attr_names: dict[str, str] | None = None,
        expr_attr_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def update_item(
        self,
        pk: str,
        sk: str,
        updates: dict[str, Any] | None = None,
        removes: list[str] | None = None,
        condition_fn: callable | None = None,
        update_expression: str | None = None,
        condition_expression: str | None = None,
        expr_attr_names: dict[str, str] | None = None,
        expr_attr_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def query(
        self,
        pk_value: str,
        sk_prefix: str | None = None,
        sk_lte: str | None = None,
        index_name: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
        scan_forward: bool = True,
    ) -> tuple[list[dict[str, Any]], str | None]:
        raise NotImplementedError

    @abstractmethod
    def transact_write(self, operations: list[TxOperation]) -> None:
        raise NotImplementedError


class LocalDynamoRepository(Repository):
    """Thread-safe in-memory DynamoDB emulator honoring PK/SK, GSI1/GSI2, conditions & txns."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[tuple[str, str], dict[str, Any]] = {}

    def _is_expired(self, item: dict[str, Any]) -> bool:
        ttl = item.get("expiresAtEpoch")
        return ttl is not None and float(ttl) <= time.time()

    def get_item(self, pk: str, sk: str, consistent_read: bool = False) -> dict[str, Any] | None:
        with self._lock:
            item = self._items.get((pk, sk))
            if item is None or self._is_expired(item):
                return None
            return copy.deepcopy(item)

    def put_item(
        self,
        item: dict[str, Any],
        condition_fn: callable | None = None,
        condition_expression: str | None = None,
        expr_attr_names: dict[str, str] | None = None,
        expr_attr_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pk = item["PK"]
        sk = item["SK"]
        with self._lock:
            existing = self._items.get((pk, sk))
            if existing is not None and self._is_expired(existing):
                existing = None
            if condition_fn is not None and not condition_fn(existing):
                raise ConditionalCheckFailedError(f"PutItem condition failed for {pk} / {sk}")
            if condition_expression == "attribute_not_exists(PK)" and existing is not None:
                raise ConditionalCheckFailedError(f"Item already exists: {pk} / {sk}")
            if (
                condition_expression == "attribute_not_exists(PK) AND attribute_not_exists(SK)"
                and existing is not None
            ):
                raise ConditionalCheckFailedError(f"Item already exists: {pk} / {sk}")
            stored = copy.deepcopy(item)
            self._items[(pk, sk)] = stored
            return copy.deepcopy(stored)

    def update_item(
        self,
        pk: str,
        sk: str,
        updates: dict[str, Any] | None = None,
        removes: list[str] | None = None,
        condition_fn: callable | None = None,
        update_expression: str | None = None,
        condition_expression: str | None = None,
        expr_attr_names: dict[str, str] | None = None,
        expr_attr_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            existing = self._items.get((pk, sk))
            if existing is not None and self._is_expired(existing):
                existing = None
            if condition_fn is not None and not condition_fn(existing):
                raise ConditionalCheckFailedError(f"UpdateItem condition failed for {pk} / {sk}")
            if existing is None:
                existing = {"PK": pk, "SK": sk}
            updated = copy.deepcopy(existing)
            if updates:
                updated.update(copy.deepcopy(updates))
            if removes:
                for attr in removes:
                    updated.pop(attr, None)
            self._items[(pk, sk)] = updated
            return copy.deepcopy(updated)

    def query(
        self,
        pk_value: str,
        sk_prefix: str | None = None,
        sk_lte: str | None = None,
        index_name: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
        scan_forward: bool = True,
    ) -> tuple[list[dict[str, Any]], str | None]:
        pk_field = "PK" if index_name is None else ("GSI1PK" if index_name == "GSI1" else "GSI2PK")
        sk_field = "SK" if index_name is None else ("GSI1SK" if index_name == "GSI1" else "GSI2SK")

        with self._lock:
            matched: list[dict[str, Any]] = []
            for item in self._items.values():
                if self._is_expired(item):
                    continue
                if item.get(pk_field) != pk_value:
                    continue
                sk_val = str(item.get(sk_field, ""))
                if sk_prefix is not None and not sk_val.startswith(sk_prefix):
                    continue
                if sk_lte is not None and sk_val > sk_lte:
                    continue
                matched.append(copy.deepcopy(item))

            matched.sort(key=lambda x: str(x.get(sk_field, "")), reverse=not scan_forward)
            offset = int(cursor) if cursor and cursor.isdigit() else 0
            page = matched[offset : offset + limit]
            next_cursor = str(offset + limit) if (offset + limit) < len(matched) else None
            return page, next_cursor

    def transact_write(self, operations: list[TxOperation]) -> None:
        if len(operations) > 100:
            raise TransactionCanceledDomainError("Exceeded DynamoDB 100-item transaction limit")
        seen_keys: set[tuple[str, str]] = set()
        for op in operations:
            key = (op.pk, op.sk)
            if key in seen_keys:
                raise TransactionCanceledDomainError(
                    f"Duplicate item targeted in same transaction: {key}"
                )
            seen_keys.add(key)

        with self._lock:
            reasons: list[str] = []
            for op in operations:
                cur = self._items.get((op.pk, op.sk))
                if cur is not None and self._is_expired(cur):
                    cur = None
                if op.condition is not None and not op.condition(cur):
                    reasons.append(f"ConditionCheckFailed:{op.pk}:{op.sk}")
                elif (
                    op.condition_expression
                    and "attribute_not_exists(PK)" in op.condition_expression
                    and cur is not None
                ):
                    reasons.append(f"ConditionalCheckFailed:{op.pk}:{op.sk}")

            if reasons:
                raise TransactionCanceledDomainError(
                    "Transaction canceled due to condition check failure", reasons=reasons
                )

            for op in operations:
                key = (op.pk, op.sk)
                if op.op == "ConditionCheck":
                    continue
                elif op.op == "Put":
                    assert op.item is not None
                    self._items[key] = copy.deepcopy(op.item)
                elif op.op == "Update":
                    cur = copy.deepcopy(self._items.get(key) or {"PK": op.pk, "SK": op.sk})
                    if op.updates:
                        cur.update(copy.deepcopy(op.updates))
                    if op.removes:
                        for attr in op.removes:
                            cur.pop(attr, None)
                    self._items[key] = cur
                elif op.op == "Delete":
                    self._items.pop(key, None)


class AwsDynamoRepository(Repository):
    """Production AWS DynamoDB single-table repository (Phase 10 live AWS)."""

    def __init__(self, table_name: str, region_name: str) -> None:
        import boto3
        from boto3.dynamodb.conditions import Key
        from botocore.exceptions import ClientError

        self._client_error = ClientError
        self._key_cls = Key
        self._resource = boto3.resource("dynamodb", region_name=region_name)
        self._client = self._resource.meta.client
        self._table = self._resource.Table(table_name)
        self._table_name = table_name

    def get_item(self, pk: str, sk: str, consistent_read: bool = False) -> dict[str, Any] | None:
        resp = self._table.get_item(
            Key={"PK": pk, "SK": sk}, ConsistentRead=consistent_read
        )
        return resp.get("Item")

    def put_item(
        self,
        item: dict[str, Any],
        condition_fn: callable | None = None,
        condition_expression: str | None = None,
        expr_attr_names: dict[str, str] | None = None,
        expr_attr_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"Item": item}
        if condition_expression:
            kwargs["ConditionExpression"] = condition_expression
        if expr_attr_names:
            kwargs["ExpressionAttributeNames"] = expr_attr_names
        if expr_attr_values:
            kwargs["ExpressionAttributeValues"] = expr_attr_values
        try:
            self._table.put_item(**kwargs)
            return item
        except self._client_error as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ConditionalCheckFailedError(str(exc)) from exc
            raise

    def update_item(
        self,
        pk: str,
        sk: str,
        updates: dict[str, Any] | None = None,
        removes: list[str] | None = None,
        condition_fn: callable | None = None,
        update_expression: str | None = None,
        condition_expression: str | None = None,
        expr_attr_names: dict[str, str] | None = None,
        expr_attr_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        names = dict(expr_attr_names or {})
        values = dict(expr_attr_values or {})
        if not update_expression:
            set_clauses = []
            for idx, (k, v) in enumerate((updates or {}).items()):
                nk = f"#u{idx}"
                vk = f":u{idx}"
                names[nk] = k
                values[vk] = v
                set_clauses.append(f"{nk} = {vk}")
            rem_clauses = []
            for idx, attr in enumerate(removes or []):
                rk = f"#r{idx}"
                names[rk] = attr
                rem_clauses.append(rk)
            parts = []
            if set_clauses:
                parts.append("SET " + ", ".join(set_clauses))
            if rem_clauses:
                parts.append("REMOVE " + ", ".join(rem_clauses))
            update_expression = " ".join(parts)

        kwargs: dict[str, Any] = {
            "Key": {"PK": pk, "SK": sk},
            "UpdateExpression": update_expression,
            "ReturnValues": "ALL_NEW",
        }
        if condition_expression:
            kwargs["ConditionExpression"] = condition_expression
        if names:
            kwargs["ExpressionAttributeNames"] = names
        if values:
            kwargs["ExpressionAttributeValues"] = values
        try:
            resp = self._table.update_item(**kwargs)
            return resp.get("Attributes", {})
        except self._client_error as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ConditionalCheckFailedError(str(exc)) from exc
            raise

    def query(
        self,
        pk_value: str,
        sk_prefix: str | None = None,
        sk_lte: str | None = None,
        index_name: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
        scan_forward: bool = True,
    ) -> tuple[list[dict[str, Any]], str | None]:
        import base64
        import json

        pk_field = "PK" if index_name is None else ("GSI1PK" if index_name == "GSI1" else "GSI2PK")
        sk_field = "SK" if index_name is None else ("GSI1SK" if index_name == "GSI1" else "GSI2SK")
        expr = self._key_cls(pk_field).eq(pk_value)
        if sk_prefix is not None:
            expr = expr & self._key_cls(sk_field).begins_with(sk_prefix)
        elif sk_lte is not None:
            expr = expr & self._key_cls(sk_field).lte(sk_lte)

        kwargs: dict[str, Any] = {
            "KeyConditionExpression": expr,
            "Limit": limit,
            "ScanIndexForward": scan_forward,
        }
        if index_name:
            kwargs["IndexName"] = index_name
        if cursor:
            kwargs["ExclusiveStartKey"] = json.loads(
                base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
            )
        resp = self._table.query(**kwargs)
        last_key = resp.get("LastEvaluatedKey")
        next_cursor = (
            base64.urlsafe_b64encode(json.dumps(last_key).encode("utf-8")).decode("ascii")
            if last_key
            else None
        )
        return resp.get("Items", []), next_cursor

    def transact_write(self, operations: list[TxOperation]) -> None:
        from boto3.dynamodb.types import TypeSerializer

        serializer = TypeSerializer()
        transact_items = []
        for op in operations:
            key = {"PK": {"S": op.pk}, "SK": {"S": op.sk}}
            if op.op == "ConditionCheck":
                item: dict[str, Any] = {
                    "TableName": self._table_name,
                    "Key": key,
                    "ConditionExpression": op.condition_expression,
                }
                if op.expr_attr_names:
                    item["ExpressionAttributeNames"] = op.expr_attr_names
                if op.expr_attr_values:
                    item["ExpressionAttributeValues"] = {
                        k: serializer.serialize(v) for k, v in op.expr_attr_values.items()
                    }
                transact_items.append({"ConditionCheck": item})
            elif op.op == "Put":
                assert op.item is not None
                put_def: dict[str, Any] = {
                    "TableName": self._table_name,
                    "Item": {k: serializer.serialize(v) for k, v in op.item.items()},
                }
                if op.condition_expression:
                    put_def["ConditionExpression"] = op.condition_expression
                if op.expr_attr_names:
                    put_def["ExpressionAttributeNames"] = op.expr_attr_names
                if op.expr_attr_values:
                    put_def["ExpressionAttributeValues"] = {
                        k: serializer.serialize(v) for k, v in op.expr_attr_values.items()
                    }
                transact_items.append({"Put": put_def})
            elif op.op == "Update":
                names = dict(op.expr_attr_names or {})
                values = dict(op.expr_attr_values or {})
                set_clauses = []
                for idx, (k, v) in enumerate((op.updates or {}).items()):
                    nk = f"#txu{idx}"
                    vk = f":txu{idx}"
                    names[nk] = k
                    values[vk] = v
                    set_clauses.append(f"{nk} = {vk}")
                rem_clauses = []
                for idx, attr in enumerate(op.removes or []):
                    rk = f"#txr{idx}"
                    names[rk] = attr
                    rem_clauses.append(rk)
                expr_parts = []
                if set_clauses:
                    expr_parts.append("SET " + ", ".join(set_clauses))
                if rem_clauses:
                    expr_parts.append("REMOVE " + ", ".join(rem_clauses))
                upd_def: dict[str, Any] = {
                    "TableName": self._table_name,
                    "Key": key,
                    "UpdateExpression": " ".join(expr_parts),
                }
                if op.condition_expression:
                    upd_def["ConditionExpression"] = op.condition_expression
                if names:
                    upd_def["ExpressionAttributeNames"] = names
                if values:
                    upd_def["ExpressionAttributeValues"] = {
                        k: serializer.serialize(v) for k, v in values.items()
                    }
                transact_items.append({"Update": upd_def})

        try:
            self._client.transact_write_items(TransactItems=transact_items)
        except self._client_error as exc:
            if exc.response["Error"]["Code"] == "TransactionCanceledException":
                reasons = [
                    r.get("Code", "None")
                    for r in exc.response.get("CancellationReasons", [])
                ]
                raise TransactionCanceledDomainError(str(exc), reasons=reasons) from exc
            raise


_LOCAL_REPO_SINGLETON = LocalDynamoRepository()


def get_repository() -> Repository:
    """Return configured repository (DynamoDB required in production-like environments)."""
    cfg = get_settings()
    if cfg.is_production_like and cfg.storage_backend != "dynamodb":
        raise RuntimeError(
            "WINTERWISE production-like environments must set WINTERWISE_STORAGE_BACKEND=dynamodb"
        )
    if cfg.storage_backend == "dynamodb":
        return AwsDynamoRepository(table_name=cfg.core_table_name, region_name=cfg.aws_region)
    return _LOCAL_REPO_SINGLETON


def repository_health_check(repo: Repository) -> dict[str, str]:
    """Perform a non-mutating storage readiness probe."""
    if isinstance(repo, LocalDynamoRepository):
        return {"backend": "local_memory", "status": "HEALTHY_LOCAL"}
    try:
        repo.get_item("HEALTH#PROBE", "PING")
        return {"backend": "dynamodb", "status": "HEALTHY"}
    except Exception as exc:
        return {"backend": "dynamodb", "status": f"UNAVAILABLE ({type(exc).__name__})"}


def reset_local_repository() -> None:
    """Reset in-memory local repository cleanly for automated tests."""
    global _LOCAL_REPO_SINGLETON
    _LOCAL_REPO_SINGLETON = LocalDynamoRepository()
