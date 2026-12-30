"""Lightweight smoke test suite for NEXUS core subsystems."""
import json
import io
import urllib.error
import os
import tempfile
from nexus import cli, doctor, memory, router, shell, tool_selector, tools


def run_all() -> dict:
    results = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append({"test": name, "passed": bool(ok), "detail": detail[:160]})

    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "test_mem.db")
        try:
            memory.remember("fact", "Test note for NEXUS", topic="smoke", db_path=db)
            rec = memory.recall("NEXUS", db_path=db)
            check("memory_remember_recall", rec.get("count", 0) >= 1)
        except Exception as e:
            check("memory_remember_recall", False, str(e))

        try:
            memory.remember("preference", "API_KEY=sk-fake-secret-should-fail", topic="sec", db_path=db)
            check("memory_blocks_secrets", False, "Secret was not blocked")
        except memory.MemoryError:
            check("memory_blocks_secrets", True)


    original_prompt_context = cli.memory.prompt_context
    try:
        cli.memory.prompt_context = lambda: "NEXUS_TEST_MEMORY_MARKER"
        prompt = cli.build_system_prompt()
        check(
            "memory_prompt_injection",
            prompt.startswith(cli.SYSTEM)
            and "NEXUS_TEST_MEMORY_MARKER" in prompt
        )

        cli.memory.prompt_context = lambda: ""
        empty_prompt = cli.build_system_prompt()
        check("memory_prompt_empty", empty_prompt == cli.SYSTEM)
    except Exception as e:
        check("memory_prompt_injection", False, str(e))
        check("memory_prompt_empty", False, str(e))
    finally:
        cli.memory.prompt_context = original_prompt_context


    # Dynamic tool selector tests.
    selector_tests = [
        ("tool_selector_app_launch", "Launch an Android app", {"launch_app"}),
        ("tool_selector_open_youtube", "Open YouTube", {"launch_app"}),
        ("tool_selector_launch_game", "Launch Asphalt 8", {"launch_app"}),
        ("tool_selector_open_notes", "Open my notes", {"manage_notes"}),
        ("tool_selector_timer", "Start a timer", set()),
        ("tool_selector_filename", "Open report.txt",
         {"open_file", "file_info", "read_text_file", "inspect_file"}),
        ("tool_selector_instruction", "How do I open an app?", set()),
        ("tool_selector_multi_intent", "Check battery and open YouTube",
         {"battery_status", "launch_app"}),
        ("tool_selector_open_pdf", "Open a PDF",
         {"find_pdfs", "open_pdf"}),
        ("tool_selector_file_find_read", "Find a file and then read it",
         {"find_files", "search_files", "file_info", "read_text_file"}),
        ("tool_selector_app_package", "Open YouTube and tell me its package name",
         {"launch_app", "list_apps"}),
        ("tool_selector_app_search", "Find installed apps", {"list_apps"}),
        ("tool_selector_battery", "How much battery is left?", {"battery_status"}),
        ("tool_selector_clipboard", "Read clipboard", {"clipboard"}),
        ("tool_selector_device", "Check device capabilities", {"device_capabilities"}),
        ("tool_selector_adb", "Check ADB status", {"android_action"}),
        ("tool_selector_file_search", "List Python files in my project",
         {"search_files", "list_folder", "find_files", "file_info"}),
        ("tool_selector_move_notes", "Move my notes into Projects",
         {"move_paths"}),
        ("tool_selector_folder_instruction", "How do I create a folder?", set()),
        ("tool_selector_count_python", "Count all Python files",
         {"count_files"}),
        ("tool_selector_general_question", "What is photosynthesis?", set()),
    ]

    for test_name, query, expected in selector_tests:
        try:
            selected = tool_selector.select_schemas(query, tools.SCHEMAS)
            actual = {
                item.get("function", {}).get("name")
                for item in selected
            }
            check(test_name, actual == expected,
                  f"Expected {sorted(expected)}, got {sorted(actual)}")
        except Exception as e:
            check(test_name, False, str(e))

    # HTTP 429 retry test. No real network requests.
    original_urlopen = router.urllib.request.urlopen
    original_sleep = router.time.sleep
    retry_state = {"calls": 0}

    class MockResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"ok": true}'

    def mock_urlopen(req, timeout=45):
        retry_state["calls"] += 1
        if retry_state["calls"] == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                429,
                "Too Many Requests",
                {"Retry-After": "0"},
                io.BytesIO(b'{"error": "rate limited"}'),
            )
        return MockResponse()

    try:
        router.urllib.request.urlopen = mock_urlopen
        router.time.sleep = lambda seconds: None
        response = router._post_json(
            "https://mock.invalid/test", {}, {}
        )
        check(
            "http_429_retry",
            response.get("ok") is True and retry_state["calls"] == 2,
        )
    except Exception as e:
        check("http_429_retry", False, str(e))
    finally:
        router.urllib.request.urlopen = original_urlopen
        router.time.sleep = original_sleep

    # Provider tool-calling tests. All requests are mocked.
    test_tool = [{
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Look something up",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    }]

    try:
        anthropic_schema = router._anthropic_tools(test_tool)
        gemini_schema = router._gemini_tools(test_tool)
        check(
            "anthropic_tool_schema",
            len(anthropic_schema) == 1
            and anthropic_schema[0]["name"] == "lookup"
            and "input_schema" in anthropic_schema[0],
        )
        check(
            "gemini_tool_schema",
            len(gemini_schema) == 1
            and gemini_schema[0]["functionDeclarations"][0]["name"] == "lookup",
        )
    except Exception as e:
        check("anthropic_tool_schema", False, str(e))
        check("gemini_tool_schema", False, str(e))

    history = [
        {"role": "system", "content": "System instructions"},
        {"role": "user", "content": "Find something"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": "call_test",
                "type": "function",
                "function": {
                    "name": "lookup",
                    "arguments": '{"query":"NEXUS"}',
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call_test",
            "content": '{"found":true}',
        },
    ]

    try:
        system_text, anthropic_history = router._anthropic_messages(history)
        check(
            "anthropic_tool_history",
            "System instructions" in system_text
            and any(
                b.get("type") == "tool_use"
                for m in anthropic_history if m["role"] == "assistant"
                for b in m["content"]
            )
            and any(
                b.get("type") == "tool_result"
                for m in anthropic_history if m["role"] == "user"
                for b in m["content"]
            ),
        )
    except Exception as e:
        check("anthropic_tool_history", False, str(e))

    try:
        _, gemini_history = router._gemini_messages(history)
        check(
            "gemini_tool_history",
            any(
                "functionCall" in part
                for m in gemini_history if m["role"] == "model"
                for part in m["parts"]
            )
            and any(
                "functionResponse" in part
                for m in gemini_history if m["role"] == "user"
                for part in m["parts"]
            ),
        )
    except Exception as e:
        check("gemini_tool_history", False, str(e))

    original_post_json = router._post_json
    try:
        captured = {}

        def fake_anthropic(url, payload, headers, timeout=45):
            captured["anthropic"] = payload
            return {
                "content": [{
                    "type": "tool_use",
                    "id": "toolu_test",
                    "name": "lookup",
                    "input": {"query": "NEXUS"},
                }],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }

        router._post_json = fake_anthropic
        msg, usage = router._call_anthropic(
            {"api_key": "fake", "base_url": "https://mock.invalid"},
            [{"role": "user", "content": "Find NEXUS"}],
            "mock-claude",
            test_tool,
            0.2,
        )
        check(
            "anthropic_mock_tool_call",
            msg.get("tool_calls", [{}])[0].get("id") == "toolu_test"
            and captured["anthropic"]["tools"][0]["name"] == "lookup"
            and usage["total_tokens"] == 15,
        )

        def fake_gemini(url, payload, headers, timeout=45):
            captured["gemini"] = payload
            return {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "functionCall": {
                                "name": "lookup",
                                "args": {"query": "NEXUS"},
                            }
                        }]
                    }
                }],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 5,
                    "totalTokenCount": 15,
                },
            }

        router._post_json = fake_gemini
        msg, usage = router._call_gemini(
            {"api_key": "fake", "base_url": "https://mock.invalid/v1beta"},
            [{"role": "user", "content": "Find NEXUS"}],
            "mock-gemini",
            test_tool,
            0.2,
        )
        check(
            "gemini_mock_tool_call",
            msg.get("tool_calls", [{}])[0].get("function", {}).get("name") == "lookup"
            and captured["gemini"]["tools"][0]["functionDeclarations"][0]["name"] == "lookup"
            and usage["total_tokens"] == 15,
        )
    except Exception as e:
        check("provider_mock_tool_calls", False, str(e))
    finally:
        router._post_json = original_post_json


    # Full agent-loop integration test. No API calls or real tools.
    original_route = router.route_chat
    original_tool_run = cli.tools.run

    try:
        state = {"calls": 0, "tool_executed": False}

        def fake_route(history, **kwargs):
            state["calls"] += 1
            if state["calls"] == 1:
                return {
                    "ok": True,
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "mock_call_1",
                            "type": "function",
                            "function": {
                                "name": "mock_test_tool",
                                "arguments": '{"value":"hello"}',
                            },
                        }],
                    },
                }
            return {
                "ok": True,
                "message": {
                    "role": "assistant",
                    "content": "Mock tool completed successfully.",
                },
            }

        def fake_tool_run(name, raw):
            state["tool_executed"] = (
                name == "mock_test_tool"
                and json.loads(raw) == {"value": "hello"}
            )
            return {"result": "tool worked"}

        router.route_chat = fake_route
        cli.tools.run = fake_tool_run

        test_history = [{"role": "system", "content": "Test system"}]
        answer = cli.run_agent(test_history)

        has_tool_result = any(
            m.get("role") == "tool"
            and m.get("tool_call_id") == "mock_call_1"
            and "tool worked" in m.get("content", "")
            for m in test_history
        )

        check(
            "full_agent_tool_loop",
            answer == "Mock tool completed successfully."
            and state["calls"] == 2
            and state["tool_executed"]
            and has_tool_result,
            "Tool call, execution, result and final response",
        )
    except Exception as e:
        check("full_agent_tool_loop", False, str(e))
    finally:
        router.route_chat = original_route
        cli.tools.run = original_tool_run

    sh = shell.run_python("print('NEXUS_TEST_OK')")
    check("shell_run_python", sh.get("success") is True and "NEXUS_TEST_OK" in (sh.get("stdout") or ""))

    st = router.TOOLS["provider_status"]({})
    check("router_status", st.get("active_provider") in router.DEFAULT_PROVIDERS)

    diag = doctor.run_diagnostics(check_network=False)
    check("doctor_core", diag.get("healthy_core") is True and not diag.get("missing_modules"))

    passed = sum(1 for r in results if r["passed"])
    return {"passed": passed, "total": len(results), "all_passed": passed == len(results), "results": results}


if __name__ == "__main__":
    out = run_all()
    print(json.dumps(out, indent=2))
    raise SystemExit(0 if out["all_passed"] else 1)
