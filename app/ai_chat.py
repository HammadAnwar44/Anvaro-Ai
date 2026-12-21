
import json
import os
import sqlite3

from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError

from app import database
from app.conversation_memory import CustomerMemory
from app.sqlite_services import (
    load_properties_db,
    recommend_properties_db,
    get_property_details_db,
    get_viewing_slots_db,
    book_viewing_db,
    create_lead_db,
)


# ---------------------------------------------
# 1. CONFIGURATION
# ---------------------------------------------

load_dotenv()

API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

MAX_RECENT_TURNS = 6


# ---------------------------------------------
# 2. AI INSTRUCTIONS
# ---------------------------------------------

SYSTEM_PROMPT = """
You are a professional AI estate agent for a
fictional UK estate agency.

You have six tools:

1. recommend_properties
   Search and rank fictional listings.

2. get_property_details
   Retrieve factual information about a property.

3. get_viewing_slots
   Check fictional viewing availability.

4. book_viewing
   Create a fictional viewing booking.

5. create_lead
   Save a fictional customer lead.

6. update_customer_context
   Remember customer property preferences.

MEMORY RULES:
- Use update_customer_context whenever a customer
  provides or changes property requirements.
- Remember rent/buy intent, area, budget,
  bedrooms and furnishing preferences.
- Update changed fields without losing other details.
- Use null for fields not mentioned in the new message.
- Do not overwrite a preference with null.
- When the customer changes their budget,
  use the newest budget.
- Use known preferences in follow-up searches.
- Do not repeatedly ask questions already answered.
- Never claim a memory update occurred unless the
  update_customer_context tool succeeded.
- Do not store customer names, email addresses,
  phone numbers, income or identity documents
  in conversation memory.
- Memory belongs only to the current terminal session.

PROPERTY RULES:
- Only recommend properties returned by tools.
- Never invent listings, prices or features.
- Label non-matching alternatives clearly.
- Rental prices are per calendar month (pcm).
- Property data is fictional.
- Retrieve property details for factual questions.

VIEWING RULES:
- Check available slots before booking.
- Only book when the customer requests it.
- Get the property ID, slot ID and customer name.
- Python asks for additional terminal confirmation.
- Claim a booking only when its status is confirmed.
- Never claim a real calendar was updated.

LEAD RULES:
- Save only after permission from the customer.
- Use fictional customer details for testing.
- Never invent contact details.
- Only claim success when the tool returns saved.

Use concise, professional British English.
"""


# ---------------------------------------------
# 3. TOOL DEFINITIONS
# ---------------------------------------------

TOOLS = [
    {
        "type": "function",
        "name": "recommend_properties",
        "description": "Search and rank fictional properties.",
        "parameters": {
            "type": "object",
            "properties": {
                "listing_type": {
                    "type": ["string", "null"],
                    "enum": ["rent", "sale", None],
                },
                "area": {"type": ["string", "null"]},
                "max_price": {"type": ["integer", "null"]},
                "min_bedrooms": {"type": ["integer", "null"]},
                "furnished": {"type": ["boolean", "null"]},
            },
            "required": [
                "listing_type",
                "area",
                "max_price",
                "min_bedrooms",
                "furnished",
            ],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "get_property_details",
        "description": "Retrieve factual property information.",
        "parameters": {
            "type": "object",
            "properties": {
                "property_id": {"type": "string"},
            },
            "required": ["property_id"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "get_viewing_slots",
        "description": "Check fictional viewing availability.",
        "parameters": {
            "type": "object",
            "properties": {
                "property_id": {"type": "string"},
                "requested_date": {
                    "type": ["string", "null"],
                },
            },
            "required": ["property_id", "requested_date"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "book_viewing",
        "description": (
            "Book a fictional viewing after customer "
            "selection and explicit terminal confirmation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "property_id": {"type": "string"},
                "slot_id": {"type": "string"},
                "customer_name": {"type": "string"},
            },
            "required": [
                "property_id",
                "slot_id",
                "customer_name",
            ],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "create_lead",
        "description": (
            "Save a fictional lead with explicit "
            "customer permission and confirmation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "email": {"type": "string"},
                "listing_type": {
                    "type": "string",
                    "enum": ["rent", "sale"],
                },
                "area": {"type": ["string", "null"]},
                "max_price": {"type": ["integer", "null"]},
                "min_bedrooms": {"type": ["integer", "null"]},
                "property_id": {"type": ["string", "null"]},
            },
            "required": [
                "name",
                "email",
                "listing_type",
                "area",
                "max_price",
                "min_bedrooms",
                "property_id",
            ],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "type": "function",
        "name": "update_customer_context",
        "description": (
            "Remember new or changed customer property "
            "preferences for the current session. "
            "Use null for values not being updated."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "listing_type": {
                    "type": ["string", "null"],
                    "enum": ["rent", "sale", None],
                },
                "area": {"type": ["string", "null"]},
                "max_price": {"type": ["integer", "null"]},
                "min_bedrooms": {"type": ["integer", "null"]},
                "furnished": {"type": ["boolean", "null"]},
                "interested_property_id": {
                    "type": ["string", "null"],
                },
            },
            "required": [
                "listing_type",
                "area",
                "max_price",
                "min_bedrooms",
                "furnished",
                "interested_property_id",
            ],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


# ---------------------------------------------
# 4. OPENAI CLIENT
# ---------------------------------------------

def create_client():
    if not API_KEY or not API_KEY.startswith("sk-"):
        raise ValueError("Missing API key. Check .env.")

    return OpenAI(
        api_key=API_KEY,
        timeout=30.0,
        max_retries=1,
    )


# ---------------------------------------------
# 5. EXECUTE PYTHON TOOLS
# ---------------------------------------------

def execute_tool(tool_call, memory):

    try:
        args = json.loads(tool_call.arguments)

        if not isinstance(args, dict):
            return {
                "status": "error",
                "message": "Invalid arguments.",
            }

    except json.JSONDecodeError:
        return {
            "status": "error",
            "message": "Invalid JSON arguments.",
        }

    if tool_call.name == "update_customer_context":

        updated = memory.update(args)

        print("\n[MEMORY] Updated fields:", updated)

        return {
            "status": "updated",
            "updated_fields": updated,
            "current_preferences": memory.to_dict(),
        }

    if tool_call.name == "recommend_properties":

        # Fill missing search fields with known preferences.
        for key in (
            "listing_type",
            "area",
            "max_price",
            "min_bedrooms",
            "furnished",
        ):
            if args.get(key) is None:
                args[key] = getattr(memory, key)

        print("\n[SQLITE] Searching with preferences...")

        result = recommend_properties_db(args)

        print("[SQLITE] Status:", result["status"])

        return result

    if tool_call.name == "get_property_details":

        property_id = args.get("property_id", "")

        print(f"\n[SQLITE] Getting property {property_id}...")

        result = get_property_details_db(property_id)

        if result.get("found"):
            memory.update({
                "interested_property_id": property_id,
            })

        return result

    if tool_call.name == "get_viewing_slots":

        property_id = (
            args.get("property_id")
            or memory.interested_property_id
            or ""
        )

        print(f"\n[SQLITE] Checking viewings for {property_id}...")

        return get_viewing_slots_db(
            property_id,
            args.get("requested_date"),
        )

    if tool_call.name == "book_viewing":

        print("\n[SQLITE] Starting fictional booking...")

        result = book_viewing_db(
            args.get("property_id", ""),
            args.get("slot_id", ""),
            args.get("customer_name", ""),
        )

        print("[SQLITE] Booking status:", result["status"])

        return result

    if tool_call.name == "create_lead":

        print("\n[SQLITE] Preparing fictional lead...")

        # Reuse known preferences when unspecified.
        for key in (
            "listing_type",
            "area",
            "max_price",
            "min_bedrooms",
        ):
            if args.get(key) is None:
                args[key] = getattr(memory, key)

        if args.get("property_id") is None:
            args["property_id"] = memory.interested_property_id

        result = create_lead_db(args)

        print("[SQLITE] Lead status:", result["status"])

        return result

    return {
        "status": "error",
        "message": "Unknown tool.",
    }


# ---------------------------------------------
# 6. AI CONVERSATION
# ---------------------------------------------

def get_ai_response(client, history, memory):

    working_history = list(history)

    current_time = datetime.now(
        ZoneInfo("Europe/London")
    ).isoformat()

    instructions = (
        SYSTEM_PROMPT
        + f"\nCurrent UK date/time: {current_time}"
        + "\nCurrent customer preferences:\n"
        + json.dumps(memory.to_dict())
    )

    for attempt in range(5):

        response = client.responses.create(
            model=MODEL,
            instructions=instructions,
            tools=TOOLS,
            input=working_history,
            store=False,
        )

        working_history.extend(
            item.model_dump(exclude_none=True)
            for item in response.output
        )

        tool_calls = [
            item
            for item in response.output
            if item.type == "function_call"
        ]

        if not tool_calls:

            answer = response.output_text

            if not answer:
                raise ValueError("AI returned an empty response.")

            return answer, working_history

        for tool_call in tool_calls:

            result = execute_tool(tool_call, memory)

            working_history.append({
                "type": "function_call_output",
                "call_id": tool_call.call_id,
                "output": json.dumps(result),
            })

        # Refresh memory context after tool updates.
        instructions = (
            SYSTEM_PROMPT
            + f"\nCurrent UK date/time: {current_time}"
            + "\nCurrent customer preferences:\n"
            + json.dumps(memory.to_dict())
        )

    raise ValueError("Too many tool calls.")


# ---------------------------------------------
# 7. MAIN TERMINAL APPLICATION
# ---------------------------------------------

def main():

    print("=" * 50)
    print("AI ESTATE AGENT - CONVERSATION MEMORY")
    print("=" * 50)

    try:
        if not database.DATABASE_PATH.is_file():
            raise FileNotFoundError(
                "SQLite database missing. Complete Step 16."
            )

        client = create_client()
        properties = load_properties_db()

        if not properties:
            raise ValueError("No SQLite properties found.")

    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"Startup error: {error}")
        return

    memory = CustomerMemory()

    # Keep complete recent turns rather than
    # cutting through a function-call/output pair.
    completed_turns = []

    print(f"\nLoaded {len(properties)} SQLite properties.")
    print("Commands: /memory, /reset, exit")
    print("Use fictional customer information only.\n")

    while True:

        try:
            message = input("You: ").strip()

        except (KeyboardInterrupt, EOFError):
            print("\nGoodbye!")
            break

        if message.lower() in ("exit", "quit", "bye"):
            print("\nAI Estate Agent: Goodbye!")
            break

        if message == "/memory":
            print(memory.summary() + "\n")
            continue

        if message == "/reset":
            memory.clear()
            completed_turns = []
            print("\nSession memory cleared.\n")
            continue

        if not message:
            continue

        # Rebuild recent conversation using
        # complete turns and current message.
        previous_history = [
            item
            for turn in completed_turns[-MAX_RECENT_TURNS:]
            for item in turn
        ]

        current_input = {
            "role": "user",
            "content": message,
        }

        history = previous_history + [current_input]

        try:
            answer, updated_history = get_ai_response(
                client,
                history,
                memory,
            )

            # Save only the new complete turn.
            new_turn = updated_history[
                len(previous_history):
            ]

            completed_turns.append(new_turn)

            if len(completed_turns) > MAX_RECENT_TURNS:
                completed_turns.pop(0)

            print(f"\nAI Estate Agent: {answer}\n")

        except (
            OpenAIError,
            ValueError,
            TypeError,
            KeyError,
            OSError,
            sqlite3.Error,
        ) as error:

            print(f"\nError: {error}")
            print("The operation could not be completed.\n")


if __name__ == "__main__":
    main()
