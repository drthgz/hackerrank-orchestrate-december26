"""OpenAI Responses REST transport, reservations, and run artifacts."""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import random
import re
import sqlite3
import ssl
import tempfile
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


PRICE_SOURCE = "https://developers.openai.com/api/docs/pricing"
LEDGER_NAME = "usage.sqlite"
NANODOLLARS_PER_DOLLAR = 1_000_000_000


class ProviderError(RuntimeError):
    """An API or transport error whose message is safe to put in a trace."""


class ResponseValidationError(ProviderError):
    """The provider returned no usable answer or tool call."""


class BudgetExceeded(RuntimeError):
    """The run has insufficient call or spend allowance for another attempt."""


@dataclass(frozen=True, slots=True)
class Prices:
    """Standard USD per million tokens."""

    input: float
    output: float
    cached_input: float = 0.0
    cache_write_30m: float | None = None
    cache_write_12h: float | None = None
    long_context_threshold: int | None = None
    long_input_multiplier: float = 1.0
    long_output_multiplier: float = 1.0

    def __post_init__(self) -> None:
        rates = (self.input, self.output, self.cached_input, self.cache_write_30m,
                 self.cache_write_12h, self.long_input_multiplier, self.long_output_multiplier)
        if any(rate is not None and (not math.isfinite(rate) or rate < 0) for rate in rates):
            raise ValueError("Prices must be finite and nonnegative")
        if min(self.long_input_multiplier, self.long_output_multiplier) < 1:
            raise ValueError("Long-context pricing multipliers must be at least 1")


STANDARD_PRICES = {
    "gpt-6.2-sol": Prices(2, 10, 0.10, 2.50, 5, 272_000, 2, 1.5),
    "gpt-6.1-terra": Prices(1, 5, 0.05, 1.25, 2.50, 272_000, 2, 1.5),
    "gpt-6-luna": Prices(0.10, 0.50, 0.01, 0.125, 0.25, 272_000, 2, 1.5),
    "gpt-5.4-mini": Prices(0.75, 4.50, 0.075),
}


def _prices_for(model: str) -> Prices | None:
    for alias, prices in STANDARD_PRICES.items():
        if model == alias or re.fullmatch(re.escape(alias) + r"-\d{4}-\d{2}-\d{2}", model):
            return prices
    return None


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    model: str = "gpt-6.2-sol"
    reasoning_effort: str = "medium"
    max_output_tokens: int = 4_096
    max_calls: int = 8
    max_cost_usd: float = 1.0
    timeout_seconds: float = 60.0
    retries: int = 2
    prices: Prices | Mapping[str, Any] | None = None
    base_url: str = "https://api.openai.com/v1"
    env_path: Path | str | None = None
    max_retry_delay_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,119}", self.model):
            raise ValueError("Invalid model identifier")
        if self.reasoning_effort not in {"none", "low", "medium", "high", "xhigh", "max"}:
            raise ValueError("Invalid reasoning effort")
        if self.max_output_tokens <= 0 or self.max_calls <= 0 or self.retries < 0:
            raise ValueError("Token and call limits must be positive and retries nonnegative")
        for number in (self.max_cost_usd, self.timeout_seconds, self.max_retry_delay_seconds):
            if not math.isfinite(number) or number <= 0:
                raise ValueError("Spend, timeout, and retry limits must be finite and positive")
        parts = urlsplit(self.base_url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment):
            raise ValueError("base_url must be an HTTPS API URL without embedded credentials")
        if isinstance(self.prices, Mapping):
            object.__setattr__(self, "prices", Prices(**self.prices))


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: dict[str, Any] | None


Transport = Callable[[str, str, Mapping[str, str], dict[str, Any] | None, float], HttpResponse]


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def file_sha256(path: Path | str) -> str:
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


_PRIVATE_TEXT = re.compile(r"(?i)(?:data:[^,\s]+;base64,|\bbearer\s+[A-Za-z0-9._~-]{8,}|\bsk-[A-Za-z0-9_-]{12,})")
_PRIVATE_FIELDS = {"api_key", "openai_api_key", "authorization", "b64_json", "image_base64",
                   "file_data", "encrypted_content"}


def _has_private_data(value: Any) -> bool:
    if isinstance(value, str):
        return bool(_PRIVATE_TEXT.search(value))
    if isinstance(value, Mapping):
        return any(str(key).lower() in _PRIVATE_FIELDS and child is not None
                   or _has_private_data(key) or _has_private_data(child) for key, child in value.items())
    if isinstance(value, (list, tuple)):
        return any(_has_private_data(child) for child in value)
    return False


def _atomic_write(path: Path | str, content: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                     dir=path.parent, prefix=f".{path.name}.") as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def atomic_write_json(path: Path | str, value: Any) -> None:
    if _has_private_data(value):
        raise ValueError("Run artifact contains embedded credentials or media")
    _atomic_write(path, _json(value) + "\n")


def save_checkpoint(path: Path | str, fingerprint: str, value: Any) -> None:
    atomic_write_json(path, {"fingerprint": fingerprint, "digest": canonical_hash(value), "value": value})


def load_checkpoint(path: Path | str, fingerprint: str) -> Any | None:
    try:
        checkpoint = json.loads(Path(path).read_text(encoding="utf-8"))
        if checkpoint["fingerprint"] == fingerprint and checkpoint["digest"] == canonical_hash(checkpoint["value"]):
            return checkpoint["value"]
    except (FileNotFoundError, UnicodeError, ValueError, TypeError, KeyError):
        pass
    return None


def _api_key(env_path: Path | str | None) -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        path = Path(env_path) if env_path is not None else Path(__file__).resolve().parents[1] / ".env"
        try:
            with path.open(encoding="utf-8-sig") as handle:
                for line in handle:
                    match = re.fullmatch(r"\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*(.*?)\s*\n?", line)
                    if match:
                        value = match.group(1)
                        quoted = re.fullmatch(r"(['\"])(.*?)\1\s*(?:#.*)?", value)
                        key = quoted.group(2) if quoted else re.split(r"\s+#", value, maxsplit=1)[0]
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            raise ProviderError("Could not read API credential file") from None
    if not key or not re.fullmatch(r"[\x21-\x7e]+", key):
        raise ProviderError("Set OPENAI_API_KEY in the environment or in the repository .env file")
    return key


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_transport(method: str, url: str, headers: Mapping[str, str],
                    payload: dict[str, Any] | None, timeout_seconds: float) -> HttpResponse:
    data = _json(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, headers=dict(headers), method=method)
    opener = build_opener(_NoRedirect())
    try:
        response = opener.open(req, timeout=timeout_seconds)
    except HTTPError as error:
        response = error
    with response:
        try:
            body = json.loads(response.read())
        except (ValueError, UnicodeError):
            body = None
        if not isinstance(body, dict):
            body = None
        return HttpResponse(response.code, dict(response.headers.items()), body)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _nanodollars(usd: Decimal) -> int:
    return int((usd * NANODOLLARS_PER_DOLLAR).to_integral_value(rounding=ROUND_CEILING))


def _money(nanodollars: int) -> Decimal:
    return Decimal(nanodollars) / NANODOLLARS_PER_DOLLAR


def _token_count(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _usage(body: dict[str, Any]) -> dict[str, Any] | None:
    raw = body.get("usage")
    if not isinstance(raw, dict):
        return None
    input_tokens = _token_count(raw.get("input_tokens"))
    output_tokens = _token_count(raw.get("output_tokens"))
    if input_tokens is None or output_tokens is None:
        return None
    details = raw.get("input_tokens_details") or {}
    output_details = raw.get("output_tokens_details") or {}
    if not isinstance(details, dict) or not isinstance(output_details, dict):
        return None
    breakdown = details.get("cache_write_tokens_details") or {}
    if not isinstance(breakdown, dict):
        return None
    cached = _token_count(details.get("cached_tokens")) or 0
    reported_writes = _token_count(details.get("cache_write_tokens")) or 0
    writes_30m = _token_count(breakdown.get("ttl_30m_tokens")) or 0
    writes_12h = _token_count(breakdown.get("ttl_12h_tokens")) or 0
    # For providers that only return the aggregate, the request uses the default 30m TTL.
    writes_30m += max(0, reported_writes - writes_30m - writes_12h)
    reasoning = _token_count(output_details.get("reasoning_tokens")) or 0
    if cached + writes_30m + writes_12h > input_tokens or reasoning > output_tokens:
        return None
    return {
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": writes_30m + writes_12h,
                                 "cache_write_tokens_details": {"ttl_30m_tokens": writes_30m,
                                                                "ttl_12h_tokens": writes_12h}},
        "output_tokens_details": {"reasoning_tokens": reasoning},
    }


def _price_tokens(input_tokens: int, output_tokens: int, prices: Prices, *,
                  cached: int = 0, writes_30m: int = 0, writes_12h: int = 0) -> int:
    write_30m_rate = prices.input if prices.cache_write_30m is None else prices.cache_write_30m
    write_12h_rate = prices.input if prices.cache_write_12h is None else prices.cache_write_12h
    input_cost = (
        (input_tokens - cached - writes_30m - writes_12h) * Decimal(str(prices.input))
        + cached * Decimal(str(prices.cached_input))
        + writes_30m * Decimal(str(write_30m_rate)) + writes_12h * Decimal(str(write_12h_rate))
    )
    output_cost = output_tokens * Decimal(str(prices.output))
    if prices.long_context_threshold is not None and input_tokens > prices.long_context_threshold:
        input_cost *= Decimal(str(prices.long_input_multiplier))
        output_cost *= Decimal(str(prices.long_output_multiplier))
    return _nanodollars((input_cost + output_cost) / 1_000_000)


def _usage_cost(usage: dict[str, Any], prices: Prices) -> int:
    details = usage["input_tokens_details"]
    writes = details["cache_write_tokens_details"]
    return _price_tokens(usage["input_tokens"], usage["output_tokens"], prices,
                         cached=details["cached_tokens"], writes_30m=writes["ttl_30m_tokens"],
                         writes_12h=writes["ttl_12h_tokens"])


def _input_ceiling(payload: dict[str, Any]) -> int:
    images = 0

    def compact(value: Any) -> Any:
        nonlocal images
        if isinstance(value, list):
            return [compact(item) for item in value]
        if isinstance(value, dict):
            if value.get("type") == "input_image":
                images += 1
                return {"type": "input_image"}
            return {key: compact(item) for key, item in value.items()}
        return value

    # Text bytes are a conservative estimate of text tokens. Leave room for the
    # service's message/schema overhead and charge a conservative allowance per image.
    return len(_json(compact(payload)).encode("utf-8")) + 2_048 + 32_000 * images


_SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY,
    endpoint TEXT NOT NULL,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    started_at TEXT NOT NULL,
    reserved_nanos INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS outcomes (
    attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id),
    ended_at TEXT NOT NULL,
    status TEXT NOT NULL,
    http_status INTEGER,
    model TEXT NOT NULL,
    request_id TEXT,
    response_id TEXT,
    usage_json TEXT,
    cost_nanos INTEGER
);
"""


class _Ledger:
    def __init__(self, run_dir: Path | str) -> None:
        self.path = Path(run_dir) / LEDGER_NAME
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=30)) as connection, connection:
            connection.executescript(_SCHEMA)

    def reserve(self, endpoint: str, purpose: str, model: str, amount: int, config: RuntimeConfig) -> int:
        with closing(sqlite3.connect(self.path, timeout=30)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if endpoint == "responses":
                count, committed = connection.execute("""
                    SELECT COUNT(*), COALESCE(SUM(COALESCE(o.cost_nanos, a.reserved_nanos)), 0)
                    FROM attempts a LEFT JOIN outcomes o ON o.attempt_id = a.id
                    WHERE a.endpoint = 'responses'
                """).fetchone()
                if count >= config.max_calls:
                    raise BudgetExceeded("Run reached its maximum number of model attempts")
                if _money(committed + amount) > Decimal(str(config.max_cost_usd)):
                    raise BudgetExceeded("Estimated cost and outstanding reservations reach the run spend ceiling")
            cursor = connection.execute("""
                INSERT INTO attempts(endpoint, purpose, model, started_at, reserved_nanos) VALUES (?, ?, ?, ?, ?)
            """, (endpoint, purpose, model, _now(), amount))
            return int(cursor.lastrowid)

    def finish(self, attempt: int, status: str, http_status: int | None, model: str,
               request_id: str | None, response_id: str | None,
               usage: dict[str, Any] | None, cost: int | None) -> None:
        with closing(sqlite3.connect(self.path, timeout=30)) as connection, connection:
            connection.execute("""
                INSERT INTO outcomes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (attempt, _now(), status, http_status, model, request_id, response_id,
                  _json(usage) if usage is not None else None, cost))


def _safe_id(value: Any, prefix: str, key: str | None) -> str | None:
    if isinstance(value, str) and re.fullmatch(prefix + r"[A-Za-z0-9_-]{1,120}", value):
        if not _has_private_data(value) and (not key or key not in value):
            return value
    return None


def _header(headers: Mapping[str, str], name: str) -> str | None:
    return next((value for key, value in headers.items() if key.lower() == name), None)


def _retry_after(headers: Mapping[str, str]) -> float | None:
    value = _header(headers, "retry-after")
    if not value:
        return None
    try:
        seconds = float(value)
        if math.isfinite(seconds) and seconds >= 0:
            return seconds
    except ValueError:
        pass
    try:
        stamp = parsedate_to_datetime(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return max(0.0, (stamp - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _matches_schema(value: Any, schema: dict[str, Any], root: dict[str, Any]) -> bool:
    """Validate the structural subset used by our prompts against fixture and live output."""
    if "$ref" in schema:
        pointer = schema["$ref"]
        if not isinstance(pointer, str) or not pointer.startswith("#/"):
            return False
        target = root
        try:
            for part in pointer[2:].split("/"):
                target = target[part.replace("~1", "/").replace("~0", "~")]
        except (KeyError, TypeError):
            return False
        return _matches_schema(value, target, root)
    if "anyOf" in schema and not any(_matches_schema(value, branch, root) for branch in schema["anyOf"]):
        return False
    if "enum" in schema and not any(_json(value) == _json(option) for option in schema["enum"]):
        return False
    if "const" in schema and _json(value) != _json(schema["const"]):
        return False
    type_map = {"object": (dict,), "array": (list,), "string": (str,), "number": (int, float),
                "integer": (int,), "boolean": (bool,), "null": (type(None),)}
    specified = schema.get("type")
    if specified is not None:
        kinds = specified if isinstance(specified, list) else [specified]
        if not any(type(value) in type_map.get(kind, ()) for kind in kinds):
            return False
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not set(schema.get("required", [])) <= value.keys():
            return False
        if schema.get("additionalProperties") is False and not value.keys() <= properties.keys():
            return False
        return all(_matches_schema(val, properties[key], root) for key, val in value.items() if key in properties)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", math.inf):
            return False
        items = schema.get("items", {})
        return all(_matches_schema(item, items, root) for item in value)
    if type(value) in (int, float):
        return schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf)
    return True


def _normalize(body: dict[str, Any], schema: dict[str, Any] | None,
               tools: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if body.get("status") != "completed" or body.get("error") is not None:
        details = body.get("incomplete_details")
        if isinstance(details, dict) and details.get("reason") == "max_output_tokens":
            raise ResponseValidationError("Model response exceeded the output token limit")
        raise ResponseValidationError("Model response did not complete")
    output = body.get("output")
    if not isinstance(output, list):
        raise ResponseValidationError("Model response has no output items")
    text_parts, calls = [], []
    call_ids = set()
    for item in output:
        if not isinstance(item, dict):
            raise ResponseValidationError("Malformed model output item")
        if item.get("type") == "function_call":
            name, call_id = item.get("name"), item.get("call_id")
            if not isinstance(name, str) or name not in tools or not isinstance(call_id, str) or not call_id:
                raise ResponseValidationError("Model called an undeclared or invalid function")
            if call_id in call_ids:
                raise ResponseValidationError("Model returned duplicate function call IDs")
            try:
                args = json.loads(item["arguments"])
                _json(args)
                parameters = tools[name].get("parameters") or {"type": "object"}
                if not isinstance(args, dict) or not _matches_schema(args, parameters, parameters):
                    raise ValueError
            except (ValueError, TypeError, KeyError, RecursionError):
                raise ResponseValidationError("Model returned invalid function arguments") from None
            calls.append({"id": item.get("id"), "call_id": call_id, "name": name, "arguments": args})
            call_ids.add(call_id)
        if item.get("type") == "message":
            content = item.get("content")
            if not isinstance(content, list):
                raise ResponseValidationError("Malformed model message content")
            for part in content:
                if not isinstance(part, dict):
                    raise ResponseValidationError("Malformed model message content")
                if part.get("type") == "refusal":
                    raise ResponseValidationError("Model refused the response")
                if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                    text_parts.append(part["text"])
    text = "".join(text_parts)
    parsed = None
    if not calls:
        if not text.strip():
            raise ResponseValidationError("Model returned no answer or tool call")
        if schema is not None:
            try:
                parsed = json.loads(text)
                _json(parsed)  # Reject nonfinite numbers even in unconstrained schema fields.
                if not _matches_schema(parsed, schema, schema):
                    raise ValueError
            except (ValueError, TypeError, KeyError, RecursionError):
                raise ResponseValidationError("Model output violates the structured response schema") from None
    return {**body, "text": text, "parsed": parsed, "tool_calls": calls, "usage": _usage(body)}


_QUOTA_CODES = {"insufficient_quota", "billing_hard_limit_reached", "billing_not_active", "quota_exceeded"}


class ResponsesClient:
    def __init__(self, config: RuntimeConfig, run_dir: Path | str, transport: Transport | None = None):
        self.config = config
        self._key = None if transport is not None else _api_key(config.env_path)
        self._transport = transport if transport is not None else _http_transport
        self._ledger = _Ledger(run_dir)

    def list_models(self) -> list[str]:
        def parse(body: dict[str, Any]) -> list[str]:
            data = body.get("data")
            if not isinstance(data, list) or any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
                                                for item in data):
                raise ResponseValidationError("Provider returned an invalid model list")
            return sorted({item["id"] for item in data})

        return self._request("GET", "models", None, "list_models", 0, parse)

    def respond(self, input: str | list, tools: list[dict] | None = None,
                schema: dict[str, Any] | None = None, purpose: str = "decision") -> dict[str, Any]:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,79}", purpose) or _has_private_data(purpose):
            raise ValueError("Purpose must be a short label")
        if _has_private_data(self.config.model) or (self._key and self._key in (purpose, self.config.model)):
            raise ValueError("Invalid model or purpose label")
        payload = {
            "model": self.config.model, "input": input, "store": False,
            "reasoning": {"effort": self.config.reasoning_effort},
            "max_output_tokens": self.config.max_output_tokens, "service_tier": "default",
        }
        declared = {}
        if tools:
            for tool in tools:
                name = tool.get("name")
                if tool.get("type") != "function" or not isinstance(name, str) or name in declared:
                    raise ValueError("Tools must be uniquely named local function definitions")
                declared[name] = tool
            payload.update(tools=tools, parallel_tool_calls=False, include=["reasoning.encrypted_content"])
        if schema is not None:
            if schema.get("type") == "json_schema":
                format_spec = {**schema, "strict": True}
                schema = format_spec["schema"]
            else:
                format_spec = {"type": "json_schema", "name": "result", "strict": True, "schema": schema}
            payload["text"] = {"format": format_spec}
        prices = self.config.prices or _prices_for(self.config.model)
        if prices is None:
            raise ProviderError("Supply standard token prices for the configured model before generating responses")
        ceiling = _input_ceiling(payload)
        # Assume all input is billed at the most expensive input rate.
        expensive_rate = max(prices.input, prices.cached_input, prices.cache_write_30m or 0,
                             prices.cache_write_12h or 0)
        reservation_prices = Prices(expensive_rate, prices.output, long_context_threshold=prices.long_context_threshold,
                                    long_input_multiplier=prices.long_input_multiplier,
                                    long_output_multiplier=prices.long_output_multiplier)
        reserved = _price_tokens(ceiling, self.config.max_output_tokens, reservation_prices)
        return self._request("POST", "responses", payload, purpose, reserved,
                             lambda body: _normalize(body, schema, declared))

    def _request(self, method: str, endpoint: str, payload: dict[str, Any] | None, purpose: str,
                 reserved: int, parse: Callable[[dict[str, Any]], Any]) -> Any:
        url = f"{self.config.base_url.rstrip('/')}/{endpoint}"
        headers = {"Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if self._key is not None:
            headers["Authorization"] = f"Bearer {self._key}"
        model = self.config.model if endpoint == "responses" else ""
        for retry in range(self.config.retries + 1):
            attempt = self._ledger.reserve(endpoint, purpose, model, reserved, self.config)
            after = None
            try:
                response = self._transport(method, url, headers, payload, self.config.timeout_seconds)
            except (URLError, OSError, http.client.HTTPException) as error:
                reason = error.reason if isinstance(error, URLError) else error
                if isinstance(reason, ssl.SSLCertVerificationError):
                    self._ledger.finish(attempt, "tls_error", None, model, None, None, None, 0)
                    raise ProviderError("Provider TLS certificate verification failed") from None
                self._ledger.finish(attempt, "transport_error", None, model, None, None, None,
                                    None if endpoint == "responses" else 0)
                detail, transient = "Provider connection failed or timed out", True
            else:
                body = response.body or {}
                returned_model = body.get("model")
                if (model and isinstance(returned_model, str)
                        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,119}", returned_model)
                        and not _has_private_data(returned_model) and (not self._key or self._key not in returned_model)):
                    reported_model = returned_model
                else:
                    reported_model = model
                usage = _usage(body) if endpoint == "responses" else None
                prices = self.config.prices or _prices_for(reported_model)
                cost = _usage_cost(usage, prices) if usage is not None and prices is not None else None
                req_id = _safe_id(_header(response.headers, "x-request-id"), "req_", self._key)
                resp_id = _safe_id(body.get("id"), "resp_", self._key)
                if 200 <= response.status < 300:
                    try:
                        result = parse(body)
                    except ResponseValidationError:
                        self._ledger.finish(attempt, "validation_error", response.status, reported_model,
                                            req_id, resp_id, usage, cost if endpoint == "responses" else 0)
                        raise
                    self._ledger.finish(attempt, "completed", response.status, reported_model,
                                        req_id, resp_id, usage, cost if endpoint == "responses" else 0)
                    return result
                provider_error = body.get("error")
                quota = isinstance(provider_error, dict) and any(
                    isinstance(provider_error.get(field), str) and provider_error[field] in _QUOTA_CODES
                    for field in ("type", "code"))
                transient = not quota and (response.status in (408, 409, 429) or 500 <= response.status < 600)
                uncertain = endpoint == "responses" and (response.status in (408, 409) or response.status >= 500)
                if cost is None and usage is None and not uncertain:
                    cost = 0
                self._ledger.finish(attempt, "quota_error" if quota else "http_error", response.status,
                                    reported_model, req_id, resp_id, usage, cost)
                detail = "Provider quota or billing limit reached" if quota else f"Provider returned HTTP {response.status}"
                after = _retry_after(response.headers)
            if not transient or retry == self.config.retries:
                raise ProviderError(detail)
            delay = (after if after is not None else min(2.0 ** min(retry, 10),
                                                         self.config.max_retry_delay_seconds))
            if delay > self.config.max_retry_delay_seconds:
                raise ProviderError(f"{detail}. Provider retry delay exceeds the configured limit")
            jitter = random.uniform(0, min(0.25, self.config.max_retry_delay_seconds - delay))
            time.sleep(delay + jitter)
        raise AssertionError("Retry loop did not run")


def write_usage_report(run_dir: Path | str, output_path: Path | str, request_count: int) -> None:
    if request_count <= 0:
        raise ValueError("request_count must be positive")
    path = Path(run_dir) / LEDGER_NAME
    rows: list[sqlite3.Row] = []
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute("""
                SELECT a.endpoint, a.model AS requested_model, a.reserved_nanos, o.model, o.status,
                       o.usage_json, o.cost_nanos
                FROM attempts a LEFT JOIN outcomes o ON o.attempt_id = a.id ORDER BY a.id
            """).fetchall()
    by_model: dict[str, Counter] = defaultdict(Counter)
    model_statuses: Counter = Counter()
    for row in rows:
        if row["endpoint"] != "responses":
            continue
        totals = by_model[row["model"] or row["requested_model"]]
        totals["attempts"] += 1
        model_statuses[row["status"] or "no_outcome_record"] += 1
        if row["usage_json"] is not None:
            usage = json.loads(row["usage_json"])
            totals["reported_calls"] += 1
            totals["input"] += usage["input_tokens"]
            totals["output"] += usage["output_tokens"]
            totals["cached"] += usage["input_tokens_details"]["cached_tokens"]
            totals["writes"] += usage["input_tokens_details"]["cache_write_tokens"]
            totals["reasoning"] += usage["output_tokens_details"]["reasoning_tokens"]
        if row["cost_nanos"] is None:
            totals["uncertain"] += 1
            totals["held"] += row["reserved_nanos"]
        else:
            totals["cost"] += row["cost_nanos"]

    lines = ["# Token usage and cost analysis", "", f"This run covered {request_count:,} requests.", "",
             "| Provider | Model | Model attempts | Calls with token counts | Input tokens | Cached reads | Cache writes | Output tokens | Reasoning tokens included in output | Estimated cost |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    grand: Counter = Counter()
    for model, totals in sorted(by_model.items()):
        grand.update(totals)
        lines.append(f"| OpenAI Responses | `{model}` | {totals['attempts']:,} | {totals['reported_calls']:,} | "
                     f"{totals['input']:,} | {totals['cached']:,} | {totals['writes']:,} | {totals['output']:,} | "
                     f"{totals['reasoning']:,} | ${_money(totals['cost']):.6f} |")
    if not by_model:
        lines.append("| None | None | 0 | 0 | 0 | 0 | 0 | 0 | 0 | $0.000000 |")
    total_tokens = grand["input"] + grand["output"]
    lines.extend(["", f"- Responses reported {total_tokens:,} tokens in total.",
                  f"- Observed use averaged {total_tokens / request_count:,.2f} tokens per request.",
                  f"- Recorded usage cost an estimated ${_money(grand['cost']):.6f} in total.",
                  f"- Estimated cost averaged ${_money(grand['cost']) / request_count:.6f} per request.",
                  f"- Model attempts with uncertain or unpriced billing totaled {grand['uncertain']:,}. "
                  f"Reservations held for those attempts totaled ${_money(grand['held']):.6f}."])
    if model_statuses:
        summary = ", ".join(f"{status.replace('_', ' ')} {count:,}" for status, count in sorted(model_statuses.items()))
        lines.extend([f"- Recorded model attempt outcomes were {summary}.",
                      f"- Cost estimates use recorded usage and standard or configured rates. [OpenAI pricing]({PRICE_SOURCE})."])
    _atomic_write(output_path, "\n".join(lines) + "\n")
