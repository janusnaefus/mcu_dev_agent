#!/usr/bin/env python3
import sys
import os
import yaml
import subprocess
from datetime import datetime
import re

import technician
import serial_monitor
import llm_client
import repo_manager
import project_analyzer

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")


def load_config(path: str):
    if not os.path.exists(path):
        print(f"[ERROR] Config file not found: {path}", file=sys.stderr)
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def print_header(config):
    print("MCU Dev Agent")
    print("-------------")
    print(f"Repo:   {config.get('repo_path')}")
    print(f"Build:  {config.get('build_command')}")
    print(f"Upload: {config.get('upload_command')}")
    print(f"Serial: {config.get('serial_port')} @ {config.get('serial_baud')}")
    print(f"Model:  {config.get('openai_model')}")
    print("")
    print("Commands: build, upload, serial [sec], test, ask , ask-edit  , task , feedback , show-project, echo , exit/quit")
    print("")

def strip_code_fences(text: str) -> str:
    lines = text.splitlines()
    # remove leading ```... line
    if lines and lines[0].lstrip().startswith("```"):
        lines = lines[1:]
    # remove trailing ``` line
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines)


def extract_expected_paths(text: str) -> list:
    """Return a list of paths mentioned in the instruction that look like project files.

    Recognizes patterns such as `src/foo.cpp` or `include/bar.h`.
    """
    patterns = re.findall(r"\b(?:src|include)/[A-Za-z0-9_./-]+\.(?:c|cpp|h|hpp|ino)\b", text)
    # normalize and deduplicate while preserving order
    seen = set()
    out = []
    for p in patterns:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out
    
def run_feedback_task(
    instruction: str,
    repo_path: str,
    build_cmd: str,
    upload_cmd: str,
    serial_port: str,
    serial_baud: int,
    model_name: str,
    system_prompt: str,
    max_iterations: int = 5,
) -> None:
    """
    Iterative feedback loop:
    - edit src/main.cpp via LLM
    - build, upload, read serial
    - ask LLM if the task is solved based on serial output
    - repeat until solved or max_iterations reached

    All activity is logged with timestamps to feedback_<timestamp>.txt
    in the repo directory. The evaluation step returns a structured
    explanation plus a final VERDICT: YES/NO, and the last evaluation
    is printed as a final summary at the end.
    """
    target_rel = "src/main.cpp"
    path = os.path.join(repo_path, target_rel)
    original_task = instruction

    # Prepare log file
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_filename = f"feedback_{timestamp}.txt"
    log_path = os.path.join(repo_path, log_filename)

    def log(line: str = "") -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msg = f"[{ts}] {line}"
        print(msg)
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception as e:
            # Fallback to console only if logging fails
            print(f"[{ts}] Agent> [WARN] failed to write log file {log_path}: {e}")

    log("Agent> Starting feedback task.")
    project_summary = project_analyzer.summarize_project(repo_path)
    project_context = project_analyzer.collect_project_context(repo_path)

    log("Agent> Instruction: {original_task}")
    log(f"Agent> Repo path: {repo_path}")
    log(f"Agent> Log file: {log_path}")
    log(f"Agent> Build command: {build_cmd}")
    log(f"Agent> Upload command: {upload_cmd}")
    log(f"Agent> Serial: {serial_port} @ {serial_baud} baud")
    log(f"Agent> Model: {model_name}")
    log(f"Agent> Max iterations: {max_iterations}")
    log("Agent> Project summary:")
    for line in project_summary.splitlines():
        log(f"Agent> {line}")

    last_build_code = None
    last_build_out = ""
    last_serial_out = ""

    # For final summary
    solved = False
    final_verdict = None  # "YES" or "NO"
    final_eval_text = ""
    last_eval_text = ""

    for iteration in range(1, max_iterations + 1):
        log(f"Agent> [feedback] Iteration {iteration}/{max_iterations} BEGIN")

        file_content = repo_manager.read_file(path)
        if file_content.startswith("[ERROR]"):
            log(f"Agent> ERROR reading file {path}:")
            log(file_content)
            return

        history_block = ""
        if iteration > 1:
            history_block = (
                "\n\nPrevious attempt summary:\n"
                f"- Last build exit code: {last_build_code}\n"
                "----- BUILD OUTPUT (truncated) -----\n"
                f"{last_build_out[-4000:]}\n"
                "----- SERIAL OUTPUT (truncated) -----\n"
                f"{last_serial_out[-4000:]}\n"
            )
            if last_eval_text:
                history_block += (
                    "\nLast evaluation from previous iteration:\n"
                    "----- EVAL START -----\n"
                    f"{last_eval_text}\n"
                    "----- EVAL END -----\n"
                )

        user_prompt = (
            "You are editing Teensy 4.1 firmware (Arduino framework, PlatformIO).\n"
            "The project consists of multiple source and header files; here is a "
            "summary of the repository structure:\n"
            f"{project_summary}\n\n"
            "We are in an iterative feedback loop: you get the current file, a task, "
            "and possibly build/serial logs and evaluations from the previous attempt.\n"
            "Your job is to modify the firmware so that the task is satisfied.\n"
            "Always treat the Task section as authoritative: if it conflicts with the "
            "current code behavior, update the code to satisfy the Task exactly "
            "(including changing string literals, timings, pin numbers, etc.).\n"
            "Prefer small, targeted changes and keep the code buildable.\n\n"
            f"Task:\n{original_task}\n"
            f"{history_block}\n"
            "Current file src/main.cpp:\n"
            "----- FILE START -----\n"
            f"{file_content}\n"
            "----- FILE END -----\n\n"
            "If you update more than one file, prefix each section with a line like\n"
            "FILE: relative/path/to/file and include the full contents of that file.\n"
            "For example:\n"
            "FILE: src/main.cpp\n"
            "<new main.cpp contents>\n"
            "FILE: include/morse.h\n"
            "<new header contents>\n"
            "FILE: src/morse.cpp\n"
            "<new source contents>\n"
            "Do not add any other commentary or delimiters.\n"
            "Return ONLY the updated files, no explanation."
        )

        # Log LLM code-edit prompt
        log(f"Agent> Sending code-edit prompt to LLM (iteration {iteration})...")
        log("Agent> LLM CODE-EDIT PROMPT START")
        log(user_prompt)
        log("Agent> LLM CODE-EDIT PROMPT END")

        try:
            new_content = llm_client.ask_model(
                model=model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except Exception as e:
            log(f"Agent> [ERROR] LLM request failed: {e}")
            return

        new_content = strip_code_fences(new_content)

        # Log LLM code-edit response
        log(f"Agent> Received code-edit response from LLM (iteration {iteration}).")
        log("Agent> LLM CODE-EDIT RESPONSE START")
        log(new_content)
        log("Agent> LLM CODE-EDIT RESPONSE END")

        log("Agent> Parsing response for potential multi-file edits...")
        file_map = repo_manager.parse_multi_file_response(new_content)
        log(f"Agent> Parsed {len(file_map)} file(s) from response")
        # Validate presence of any expected files mentioned in the task
        expected = extract_expected_paths(original_task)
        if expected:
            missing = [p for p in expected if p not in file_map]
            if missing:
                log(f"Agent> Missing expected files in LLM response: {missing}")
                followup_prompt = (
                    "The previous response did not include the requested files:\n"
                    f"{', '.join(missing)}\n"
                    "Please return ONLY the missing files, each prefixed with\n"
                    "a line `FILE: relative/path/to/file` followed by the full file contents.\n"
                    "Do not include any other text."
                )
                try:
                    followup = llm_client.ask_model(
                        model=model_name,
                        system_prompt=system_prompt,
                        user_prompt=followup_prompt,
                    )
                    followup = strip_code_fences(followup)
                    log("Agent> Received follow-up response from LLM for missing files")
                    log(followup)
                    follow_map = repo_manager.parse_multi_file_response(followup)
                    # merge follow_map into file_map
                    for k, v in follow_map.items():
                        file_map[k] = v
                except Exception as e:
                    log(f"Agent> [WARN] follow-up LLM request failed: {e}")
        for rel_path, content in file_map.items():
            abs_path = os.path.join(repo_path, rel_path)
            log(f"Agent> Writing file {rel_path}")
            msg = repo_manager.write_file(abs_path, content)
            log(msg)
        try:
            # stage all changed files
            for rel_path in file_map.keys():
                subprocess.run(["git", "-C", repo_path, "add", rel_path], check=False)
            subprocess.run(
                [
                    "git",
                    "-C",
                    repo_path,
                    "commit",
                    "-m",
                    f"Feedback iteration {iteration}: {original_task[:40]}",
                ],
                check=False,
            )
        except Exception as e:
            log(f"Agent> [WARN] git commit failed: {e}")

        # Build
        log("Agent> Building firmware...")
        build_code, build_out = technician.build(repo_path, build_cmd)
        last_build_code = build_code
        last_build_out = build_out
        log(f"Agent> Build exit code: {build_code}")
        log("Agent> BUILD OUTPUT START")
        log(build_out)
        log("Agent> BUILD OUTPUT END")

        if build_code != 0:
            log("Agent> Build failed; including log in next iteration.")
            log(f"Agent> [feedback] Iteration {iteration}/{max_iterations} END (build failed)")
            # Keep final_verdict as-is; no eval when build fails
            continue

        # Run unit tests if available
        log("Agent> Running unit tests...")
        test_code, test_out = technician.test(repo_path)
        log(f"Agent> Test exit code: {test_code}")
        log("Agent> TEST OUTPUT START")
        log(test_out)
        log("Agent> TEST OUTPUT END")
        if test_code != 0:
            log("Agent> Tests failed; including log in next iteration.")
            log(f"Agent> [feedback] Iteration {iteration}/{max_iterations} END (tests failed)")
            continue

        # Upload
        log("Agent> Uploading firmware to Teensy...")
        upload_code, upload_out = technician.upload(repo_path, upload_cmd)
        log(f"Agent> Upload exit code: {upload_code}")
        log("Agent> UPLOAD OUTPUT START")
        log(upload_out)
        log("Agent> UPLOAD OUTPUT END")

        if upload_code != 0:
            log("Agent> Upload failed; including log in next iteration.")
            log(f"Agent> [feedback] Iteration {iteration}/{max_iterations} END (upload failed)")
            # No eval when upload fails
            continue

        # Serial
        log("Agent> Reading serial output for 5 seconds...")
        serial_out = serial_monitor.read_serial(
            serial_port, serial_baud, duration_s=5.0
        )
        last_serial_out = serial_out
        log("Agent> SERIAL OUTPUT START")
        log(serial_out)
        log("Agent> SERIAL OUTPUT END")

        # Evaluation step: ask model for structured explanation + VERDICT
        code_snippet = new_content # new_content[-4000:]  # keep prompt size under control

        eval_prompt = (
            "You are evaluating whether a Teensy 4.1 firmware change satisfied a task.\n"
            "You will receive the task description, the latest serial output, and the "
            "current src/main.cpp code.\n"
            "Provide a SHORT structured assessment with the following format:\n"
            "ACHIEVED: <one or two short phrases about what clearly works>\n"
            "MISSING: <one or two short phrases about what is wrong or unclear>\n"
            "CONFIDENCE: <HIGH/MEDIUM/LOW>\n"
            "NEXT_ACTION: <one or two short, concrete suggestions for how to change "
            "the firmware in the next iteration; refer to specific constants, variables, "
            "or logic where possible>\n"
            "VERDICT: <YES or NO>\n"
            "YES = the task is clearly satisfied; "
            "NO = the task is not satisfied or it is unclear.\n\n"
            f"Task:\n{original_task}\n\n"
            "Serial output:\n"
            "----- SERIAL START -----\n"
            f"{serial_out}\n"
            "----- SERIAL END -----\n\n"
            "Current code (src/main.cpp, truncated):\n"
            "----- CODE START -----\n"
            f"{code_snippet}\n"
            "----- CODE END -----\n"
        )

        log("Agent> Sending evaluation prompt to LLM...")
        log("Agent> LLM EVAL PROMPT START")
        log(eval_prompt)
        log("Agent> LLM EVAL PROMPT END")

        try:
            eval_reply = llm_client.ask_model(
                model=model_name,
                system_prompt=system_prompt,
                user_prompt=eval_prompt,
            )
        except Exception as e:
            log(f"Agent> [ERROR] LLM eval request failed: {e}")
            return

        log("Agent> LLM EVAL RESPONSE START")
        log(eval_reply)
        log("Agent> LLM EVAL RESPONSE END")

        # Store last evaluation for final summary and next iteration
        final_eval_text = eval_reply
        last_eval_text = eval_reply

        # Parse VERDICT line
        verdict_line = ""
        for line in eval_reply.splitlines():
            if line.strip().upper().startswith("VERDICT"):
                verdict_line = line
                break

        parsed_verdict = ""
        if verdict_line:
            # Accept "VERDICT: YES", "VERDICT YES", etc.
            upper = verdict_line.upper()
            if ":" in upper:
                _, after = upper.split(":", 1)
                parsed_verdict = after.strip()
            else:
                parts = upper.split()
                if len(parts) >= 2:
                    parsed_verdict = parts[1].strip()
        else:
            # Fallback: old behaviour (first token of full reply)
            parsed_verdict = eval_reply.strip().upper().split()[0]

        tokens = parsed_verdict.split()
        if tokens and tokens[0] == "YES":
            solved = True
            final_verdict = "YES"
            log("Agent> Feedback task considered SOLVED based on evaluation.")
            log(f"Agent> [feedback] Iteration {iteration}/{max_iterations} END (SOLVED)")
            break
        else:
            final_verdict = "NO"
            log("Agent> Feedback task not yet solved; iterating...")
            log(f"Agent> [feedback] Iteration {iteration}/{max_iterations} END (continue)")

    if not solved:
        log("Agent> Reached maximum iterations without clear success.")
        if final_verdict is None:
            final_verdict = "NO"

    # Final summary for the user
    log("Agent> Feedback task finished.")
    log(f"Agent> FINAL VERDICT: {final_verdict}")
    if final_eval_text:
        log("Agent> FINAL EVALUATION SUMMARY START")
        for line in final_eval_text.splitlines():
            log(line)
        log("Agent> FINAL EVALUATION SUMMARY END")
    else:
        log("Agent> No evaluation text available.")
    log(f"Agent> Final log file: {log_path}")

def main():

    pending_edit = None  # a dict: {"path": "...", "new_content": "..."}

    config = load_config(CONFIG_PATH)
    print_header(config)

    repo_path = config.get("repo_path")
    build_cmd = config.get("build_command", "platformio run")
    upload_cmd = config.get("upload_command", "platformio run -t upload")

    serial_port = config.get("serial_port")
    serial_baud = int(config.get("serial_baud", 115200))
    
    model_name = config.get("openai_model", "gpt-4.1-mini")

    system_prompt = (
        "You are an AI firmware development assistant focused on microcontrollers, "
        "especially Teensy 4.1 with PlatformIO and Arduino framework. "
        "Answer concisely and technically, focusing on clear explanations and code."
    )
    
    repo_manager.init_git(repo_path)

    while True:
        try:
            user_input = input("You> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not user_input:
            continue

        if user_input.lower() in {"exit", "quit"}:
            print("Bye.")
            break

        if user_input.lower() == "build":
            print("Agent> Building...")
            code, out = technician.build(repo_path, build_cmd)
            print(out)
            print(f"Agent> Build exit code: {code}")
            continue

        if user_input.lower() == "test":
            print("Agent> Running unit tests...")
            code, out = technician.test(repo_path)
            print(out)
            print(f"Agent> Test exit code: {code}")
            continue

        if user_input.lower() == "upload":
            print("Agent> Uploading...")
            code, out = technician.upload(repo_path, upload_cmd)
            print(out)
            print(f"Agent> Upload exit code: {code}")
            continue
            
        if user_input.lower().startswith("serial"):
            # allow optional duration: "serial 10"
            parts = user_input.split()
            duration = 5.0
            if len(parts) >= 2:
                try:
                    duration = float(parts[1])
                except ValueError:
                    print("Agent> Invalid duration, using default 5s.")

            print(f"Agent> Reading serial from {serial_port} @ {serial_baud} for {duration} s...")
            out = serial_monitor.read_serial(serial_port, serial_baud, duration_s=duration)
            print(out)
            continue
        
        if user_input.lower().startswith("ask "):
            question = user_input[4:].strip()
            if not question:
                print("Agent> Please provide a question after 'ask'.")
                continue

            print(f"Agent> Asking model {model_name} ...")
            try:
                reply = llm_client.ask_model(
                    model=model_name,
                    system_prompt=system_prompt,
                    user_prompt=question,
                )
            except Exception as e:
                print(f"Agent> [ERROR] LLM request failed: {e}")
                continue

            print("Agent> " + "-" * 40)
            print(reply)
            print("Agent> " + "-" * 40)
            continue
            
        if user_input.startswith("show "):
            rel = user_input[5:].strip()
            path = os.path.join(repo_path, rel)
            print(repo_manager.read_file(path))
            continue
            
        if user_input.startswith("ask-edit "):
            parts = user_input.split(maxsplit=2)
            if len(parts) < 3:
                print("Usage: ask-edit <file> <instruction>")
                continue

            rel = parts[1]
            instruction = parts[2]
            path = os.path.join(repo_path, rel)

            file_content = repo_manager.read_file(path)

            if file_content.startswith("[ERROR]"):
                print(file_content)
                continue

            print(f"Agent> Asking model to edit {rel} ...")

            user_prompt = (
                "Here is the file:\n\n"
                "----- FILE START -----\n"
                f"{file_content}\n"
                "----- FILE END -----\n\n"
                f"Edit this file according to the instruction:\n{instruction}\n\n"
                "Return ONLY the full updated file content, no explanation."
            )

            try:
                new_content = llm_client.ask_model(
                    model=model_name,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
            except Exception as e:
                print(f"[ERROR] LLM request failed: {e}")
                continue
            
            new_content = strip_code_fences(new_content)

            pending_edit = {"path": path, "content": new_content}

            print("Agent> Proposed edit stored. Use 'apply' to write it, or 'show-diff' to inspect.")
            continue
            
        if user_input == "show-diff":
            print(repo_manager.git_diff(repo_path))
            continue

        if user_input == "apply":
            if not pending_edit:
                print("Agent> No pending edit.")
                continue

            print(f"Agent> Applying edit to {pending_edit['path']} ...")
            msg = repo_manager.write_file(pending_edit["path"], pending_edit["content"])
            print(msg)

            # stage + commit
            subprocess.run(["git", "-C", repo_path, "add", pending_edit["path"]])
            subprocess.run(["git", "-C", repo_path, "commit", "-m", "Agent edit"])

            pending_edit = None
            continue
            
        if user_input.startswith("task "):
            instruction = user_input[5:].strip()
            if not instruction:
                print("Agent> Please provide an instruction after 'task'.")
                continue

            target_rel = "src/main.cpp"
            path = os.path.join(repo_path, target_rel)

            file_content = repo_manager.read_file(path)
            if file_content.startswith("[ERROR]"):
                print(file_content)
                continue

            # refresh project information in case files changed earlier
            project_summary = project_analyzer.summarize_project(repo_path)
            project_context = project_analyzer.collect_project_context(repo_path)

            print(f"Agent> Running full task on {target_rel} ...")

            # 1) Ask model to edit the file
            user_prompt = (
                "You are editing Teensy 4.1 firmware (Arduino framework, PlatformIO).\n"
                "The project consists of multiple source and header files; here is a "
                "summary of the repository structure:\n"
                f"{project_summary}\n\n"
                "Below are the contents of the source/header files (truncated):\n"
                f"{project_context}\n\n"
                "I will build, upload to the MCU, and observe serial output after your edit.\n\n"
                "Current file:\n"
                "----- FILE START -----\n"
                f"{file_content}\n"
                "----- FILE END -----\n\n"
                "If you update more than one file, prefix each section with a line like:\n"
                "FILE: relative/path/to/file and include the full contents of that file.\n"
                "For example:\n"
                "FILE: src/main.cpp\n"
                "<new main.cpp contents>\n"
                "FILE: include/morse.h\n"
                "<new header contents>\n"
                "FILE: src/morse.cpp\n"
                "<new source contents>\n"
                "Do not add any other commentary or delimiters.\n"
                "Return ONLY the updated files, no explanation."
            )

            try:
                new_content = llm_client.ask_model(
                    model=model_name,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
            except Exception as e:
                print(f"Agent> [ERROR] LLM request failed: {e}")
                continue

            new_content = strip_code_fences(new_content)

            # debug output: show what the model returned
            print("Agent> LLM response (raw):")
            print(new_content)

            # 2) Parse and write files
            file_map = repo_manager.parse_multi_file_response(new_content, default_path=target_rel)
            print(f"Agent> Parsed {len(file_map)} file(s) from response")
            # Validate presence of any expected files mentioned in the instruction
            expected = extract_expected_paths(instruction)
            if expected:
                missing = [p for p in expected if p not in file_map]
                if missing:
                    print(f"Agent> Missing expected files in LLM response: {missing}")
                    followup_prompt = (
                        "The previous response did not include the requested files:\n"
                        f"{', '.join(missing)}\n"
                        "Please return ONLY the missing files, each prefixed with\n"
                        "a line `FILE: relative/path/to/file` followed by the full file contents.\n"
                        "Do not include any other text."
                    )
                    try:
                        followup = llm_client.ask_model(
                            model=model_name,
                            system_prompt=system_prompt,
                            user_prompt=followup_prompt,
                        )
                        followup = strip_code_fences(followup)
                        print("Agent> Received follow-up response from LLM for missing files")
                        print(followup)
                        follow_map = repo_manager.parse_multi_file_response(followup)
                        for k, v in follow_map.items():
                            file_map[k] = v
                    except Exception as e:
                        print(f"Agent> [WARN] follow-up LLM request failed: {e}")
            for rel_path, content in file_map.items():
                abs_path = os.path.join(repo_path, rel_path)
                print(f"Agent> Writing {rel_path}...")
                print(repo_manager.write_file(abs_path, content))
            try:
                for rel_path in file_map.keys():
                    subprocess.run(["git", "-C", repo_path, "add", rel_path], check=False)
                subprocess.run(["git", "-C", repo_path, "commit", "-m", f"Task: {instruction[:50]}"], check=False)
            except Exception as e:
                print(f"Agent> [WARN] git commit failed: {e}")

            # 3) Build
            print("Agent> Building...")
            code, out = technician.build(repo_path, build_cmd)
            print(out)
            print(f"Agent> Build exit code: {code}")
            if code != 0:
                print("Agent> Build failed, stopping task.")
                continue
            # run tests if available
            print("Agent> Running unit tests...")
            tcode, tout = technician.test(repo_path)
            print(tout)
            print(f"Agent> Test exit code: {tcode}")
            if tcode != 0:
                print("Agent> Tests failed, stopping task.")
                continue

            # 4) Upload
            print("Agent> Uploading...")
            code, out = technician.upload(repo_path, upload_cmd)
            print(out)
            print(f"Agent> Upload exit code: {code}")
            if code != 0:
                print("Agent> Upload failed, stopping task.")
                continue

            # 5) Serial observe
            print("Agent> Reading serial for 5s...")
            serial_out = serial_monitor.read_serial(serial_port, serial_baud, duration_s=5.0)
            print(serial_out)

            continue
            
        if user_input.startswith("feedback "):
            instruction = user_input[9:].strip()
            if not instruction:
                print("Agent> Please provide an instruction after 'feedback'.")
                continue

            run_feedback_task(
                instruction=instruction,
                repo_path=repo_path,
                build_cmd=build_cmd,
                upload_cmd=upload_cmd,
                serial_port=serial_port,
                serial_baud=serial_baud,
                model_name=model_name,
                system_prompt=system_prompt,
            )
            continue
        if user_input.lower() == "show-project":
            print("Agent> Scanning project structure...")
            summary = project_analyzer.summarize_project(repo_path)
            print(summary)
            continue
        if user_input.lower().startswith("echo "):
            print("Agent> " + user_input[5:])
            continue

        # Fallback (later: send to LLM)
        print("Agent> (unrecognized command) " + user_input)


if __name__ == "__main__":
    main()
