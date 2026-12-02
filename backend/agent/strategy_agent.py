"""
Core LLM strategy agent with MCP-style tool loop.
Uses Groq's OpenAI-compatible API to drive a sequential agentic workflow.
Model priority: openai/gpt-oss-120b → qwen/qwen3.8-27b → openai/gpt-oss-20b
Automatically falls back to the next model on rate-limit or server errors.
Supports streaming callbacks for real-time Streamlit UI updates.
"""
import asyncio
import json
from typing import Callable, Optional

from openai import AsyncOpenAI

from backend.config import settings
from backend.agent.prompts import SYSTEM_PROMPT, TOOL_CALL_GUIDE
from backend.mcp.tools import (
    scan_expiring_inventory,
    find_relevant_customers,
    build_strategy_inputs,
    decide_campaign_strategy,
    write_campaign_record,
    render_campaign_payload,
)

import itertools

# ── LLM clients (cached by provider & key) ───────────────────────────────────
_clients: dict[str, AsyncOpenAI] = {}
_gemini_keys: list = settings.GEMINI_API_KEYS or ([settings.GEMINI_API_KEY] if settings.GEMINI_API_KEY else [])
_gemini_cycle = itertools.cycle(_gemini_keys) if _gemini_keys else None


def get_gemini_client(api_key: str | None = None) -> AsyncOpenAI:
    key = api_key or (next(_gemini_cycle) if _gemini_cycle else settings.GEMINI_API_KEY)
    cache_key = f"gemini_{key}"
    if cache_key not in _clients:
        _clients[cache_key] = AsyncOpenAI(
            api_key=key,
            base_url=settings.GEMINI_BASE_URL,
        )
    return _clients[cache_key]


def get_groq_client() -> AsyncOpenAI:
    if "groq" not in _clients:
        _clients["groq"] = AsyncOpenAI(
            api_key=settings.GROQ_API_KEY,
            base_url=settings.GROQ_BASE_URL,
        )
    return _clients["groq"]


def get_client(model: str | None = None, api_key: str | None = None) -> tuple[AsyncOpenAI, str]:
    """Return (client, model_name) for the given model with rotating key support."""
    target = model or settings.GROQ_MODELS[0]
    if "gemini" in target.lower():
        return get_gemini_client(api_key), target
    else:
        return get_groq_client(), target



# ── Tool registry ─────────────────────────────────────────────────────────────
TOOL_REGISTRY = {
    "scan_expiring_inventory": scan_expiring_inventory,
    "find_relevant_customers": find_relevant_customers,
    "build_strategy_inputs": build_strategy_inputs,
    "decide_campaign_strategy": decide_campaign_strategy,
    "write_campaign_record": write_campaign_record,
    "render_campaign_payload": render_campaign_payload,
}

# ── Tool schemas — OpenAI function-calling format ────────────────────────────
# Groq uses OpenAI's format: tools[].type="function" + tools[].function.parameters
# (NOT Anthropic's input_schema)
TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "build_strategy_inputs",
            "description": (
                "Fetch all context needed for strategy decision: customer profile, "
                "product details, purchase graph from Neo4j, and similar past campaign "
                "outcomes from ChromaDB. Always call this FIRST."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {"type": "string", "description": "Customer ID e.g. C001"},
                    "product_id":  {"type": "string", "description": "Product ID e.g. P001"},
                },
                "required": ["customer_id", "product_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "decide_campaign_strategy",
            "description": (
                "Validate and structure your campaign strategy decision. Pass your full "
                "reasoned decision including strategy type, discount percentage, reasoning "
                "chain, confidence, and message draft. Call AFTER build_strategy_inputs."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id":           {"type": "string"},
                    "product_id":            {"type": "string"},
                    "customer_name":         {"type": "string"},
                    "product_name":          {"type": "string"},
                    "loyalty_tier":          {"type": "string", "enum": ["GOLD", "SILVER", "BRONZE"]},
                    "price_sensitivity":     {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
                    "category":              {"type": "string"},
                    "days_to_expiry":        {"type": "integer"},
                    "urgency_tier":          {"type": "string", "enum": ["HOT", "WARM", "COOL"]},
                    "max_discount_pct":      {"type": "number"},
                    "avg_discount_threshold":{"type": "number"},
                    "strategy": {
                        "type": "string",
                        "enum": ["NOTIFY_ONLY", "DISCOUNT_OFFER", "SKIP"],
                        "description": "The chosen campaign strategy",
                    },
                    "discount_pct": {
                        "type": "number",
                        "description": "Discount percentage — 0 for SKIP or NOTIFY_ONLY",
                    },
                    "confidence": {
                        "type": "string",
                        "enum": ["HIGH", "MEDIUM", "LOW"],
                    },
                    "reasoning": {
                        "type": "string",
                        "description": "Full step-by-step reasoning chain",
                    },
                    "message_draft": {
                        "type": "string",
                        "description": "WhatsApp-style message to send to customer",
                    },
                },
                "required": [
                    "customer_id", "product_id", "strategy", "discount_pct",
                    "confidence", "reasoning", "message_draft",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_campaign_record",
            "description": (
                "Persist the campaign decision to Postgres, Neo4j, and ChromaDB. "
                "Call AFTER decide_campaign_strategy. Pass the full decision dict."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id":       {"type": "string"},
                    "product_id":        {"type": "string"},
                    "customer_name":     {"type": "string"},
                    "product_name":      {"type": "string"},
                    "loyalty_tier":      {"type": "string"},
                    "price_sensitivity": {"type": "string"},
                    "category":          {"type": "string"},
                    "strategy":          {"type": "string"},
                    "discount_pct":      {"type": "number"},
                    "days_to_expiry":    {"type": "integer"},
                    "urgency_tier":      {"type": "string"},
                    "reasoning":         {"type": "string"},
                    "confidence":        {"type": "string"},
                    "message_draft":     {"type": "string"},
                    "urgency_score":     {"type": "number"},
                },
                "required": ["customer_id", "product_id", "strategy", "reasoning", "message_draft"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "render_campaign_payload",
            "description": (
                "Fetch the campaign from Postgres and return a fully formatted "
                "display payload for the UI. Call LAST with the campaign_id returned "
                "by write_campaign_record."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "campaign_id": {
                        "type": "string",
                        "description": "Campaign ID returned by write_campaign_record",
                    },
                },
                "required": ["campaign_id"],
            },
        },
    },
]


# ── Tool executor ─────────────────────────────────────────────────────────────

async def execute_tool(tool_name: str, tool_input: dict) -> str:
    """Execute a named tool and return JSON-serialized result."""
    fn = TOOL_REGISTRY.get(tool_name)
    if not fn:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})

    try:
        result = await fn(**tool_input)
        return json.dumps(result, default=str)
    except Exception as e:
        import traceback
        return json.dumps({
            "error": str(e),
            "traceback": traceback.format_exc()[:500],
        })


# ── Main agent loop ───────────────────────────────────────────────────────────

async def run_campaign_agent(
    customer_id: str,
    product_id: str,
    stream_callback: Optional[Callable[[str], None]] = None,
) -> dict:
    """
    Run the full campaign agent for a single customer-product pair.

    Args:
        customer_id: e.g. "C001"
        product_id:  e.g. "P001"
        stream_callback: optional callable(text) for live Streamlit updates

    Returns:
        Fully formatted campaign payload dict from render_campaign_payload
    """
    def _emit(text: str):
        if stream_callback:
            stream_callback(text)

    _emit(f"🤖 **Starting agent**: {customer_id} × {product_id}\n\n")

    # OpenAI-format messages — system goes as first message with role "system"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Run a campaign strategy analysis for:\n"
                f"- Customer ID: {customer_id}\n"
                f"- Product ID: {product_id}\n\n"
                f"Follow the strategy framework exactly. "
                f"Call build_strategy_inputs first, then decide_campaign_strategy, "
                f"then write_campaign_record, then render_campaign_payload.\n\n"
                f"{TOOL_CALL_GUIDE}"
            ),
        },
    ]

    final_payload = None
    iteration = 0
    max_iterations = 10

    while iteration < max_iterations:
        iteration += 1

        # ── Model fallback loop ────────────────────────────────────────────
        response = None
        last_exc = None
        for model_name in settings.GROQ_MODELS:
            is_gemini = "gemini" in model_name.lower()
            num_key_attempts = max(1, len(settings.GEMINI_API_KEYS)) if is_gemini else 1

            for key_idx in range(num_key_attempts):
                client, _ = get_client(model_name)
                try:
                    response = await client.chat.completions.create(
                        model=model_name,
                        max_tokens=settings.LLM_MAX_TOKENS,
                        tools=TOOL_SCHEMAS,
                        tool_choice="auto",
                        messages=messages,
                    )
                    if iteration == 1:
                        _emit(f"🧠 **Model**: `{model_name}`\n\n")
                    last_exc = None
                    break  # success with this key
                except Exception as exc:
                    last_exc = exc
                    err_str = str(exc)
                    is_rate_limit = any(c in err_str.lower() for c in ["429", "413", "500", "503", "overloaded", "rate_limit", "too large", "tokens per minute", "quota"])
                    if is_rate_limit:
                        if is_gemini and key_idx < num_key_attempts - 1:
                            _emit(f"⏳ `{model_name}` key limit hit — rotating to next Gemini key ({key_idx + 2}/{num_key_attempts})...\n\n")
                            continue  # try next key in the pool immediately
                        else:
                            is_daily = "per day" in err_str or "TPD" in err_str
                            label = "daily limit" if is_daily else "rate / token limit"
                            _emit(f"⚠️ `{model_name}` {label} ({err_str[:80]}…) — trying next model\n\n")
                            break
                    raise  # non-retryable error — re-raise immediately

            if response is not None:
                break  # got a response, stop trying models

        if last_exc:
            raise last_exc  # all models failed


        choice = response.choices[0]
        msg = choice.message

        # Emit any text reasoning (including reasoning model tokens)
        reasoning_text = getattr(msg, "reasoning", None) or getattr(msg, "reasoning_content", None) or msg.content
        if reasoning_text and str(reasoning_text).strip():
            _emit(f"**Reasoning:** {reasoning_text}\n\n")

        # Stop if no more tool calls
        if choice.finish_reason == "stop":
            _emit("✅ **Agent complete.**\n")
            break

        if choice.finish_reason != "tool_calls":
            _emit(f"⚠️ Unexpected finish_reason: {choice.finish_reason}\n")
            break

        # Append assistant message (with tool_calls) to history
        messages.append(msg)

        # Process each tool call
        if not msg.tool_calls:
            break

        for tool_call in msg.tool_calls:
            tool_name  = tool_call.function.name
            tool_input = json.loads(tool_call.function.arguments)
            tool_id    = tool_call.id

            _emit(f"🔧 **Calling tool**: `{tool_name}`\n")
            _emit(f"   Input: `{json.dumps(tool_input, default=str)[:200]}...`\n\n")

            result_str  = await execute_tool(tool_name, tool_input)
            result_data = json.loads(result_str)

            # Capture final payload
            if tool_name == "render_campaign_payload" and "error" not in result_data:
                final_payload = result_data
                _emit(f"📋 **Campaign created**: `{result_data.get('campaign_id', 'N/A')}`\n")
                _emit(f"   Strategy: **{result_data.get('strategy_badge', '')}**\n")
                _emit(f"   Confidence: {result_data.get('confidence_badge', '')}\n\n")

            # Append tool result — OpenAI format uses role="tool"
            messages.append({
                "role":         "tool",
                "tool_call_id": tool_id,
                "content":      result_str,
            })

            # ── Retroactive history trimming ───────────────────────────────────
            # Now that decide_campaign_strategy has executed, the LLM has already
            # reasoned over the full Graph + RAG evidence and committed its
            # decision in its own tool_call arguments.
            # We retroactively slim the earlier build_strategy_inputs message so
            # Turns 3 (write_campaign_record) and 4 (render_campaign_payload)
            # carry ~1,200 fewer context tokens without any quality loss.
            if tool_name == "decide_campaign_strategy" and "error" not in result_data:
                KEEP_FIELDS = {
                    "customer_id", "customer_name", "product_id", "product_name",
                    "loyalty_tier", "price_sensitivity", "days_to_expiry",
                    "urgency_tier", "max_discount_pct", "campaign_fatigue_score",
                    "last_2_outcomes", "last_campaign_outcome", "churn_risk",
                }
                for m in messages:
                    # Only plain dicts are trimable — LLM response messages are
                    # Pydantic ChatCompletionMessage objects that have no .get()
                    if not isinstance(m, dict):
                        continue
                    if m.get("role") == "tool":
                        try:
                            content_obj = json.loads(m.get("content", "{}"))
                            # Identify the build_strategy_inputs result by a field
                            # that only it contains (rag_similar_campaigns)
                            if "rag_similar_campaigns" in content_obj:
                                trimmed = {k: content_obj[k] for k in KEEP_FIELDS if k in content_obj}
                                m["content"] = json.dumps(trimmed)
                        except Exception:
                            pass  # don't crash the loop over a trim failure

    if not final_payload:
        _emit("⚠️ **Agent did not complete a campaign** — returning partial result.\n")
        final_payload = {
            "customer_id": customer_id,
            "product_id":  product_id,
            "strategy":    "UNKNOWN",
            "error":       "Agent loop completed without render_campaign_payload call",
        }

    return final_payload
