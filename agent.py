#!/usr/bin/env python3
import sys
import os
import yaml
import subprocess

import technician
import serial_monitor
import llm_client
import repo_manager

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
    print("Commands: build, upload, serial [sec], ask <question>, ask-edit <file> <instruction>, task <instruction>, echo <text>, exit/quit")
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

            print(f"Agent> Running full task on {target_rel} ...")

            # 1) Ask model to edit the file
            user_prompt = (
                "You are editing Teensy 4.1 firmware (Arduino framework, PlatformIO).\n"
                "I will build, upload to the MCU, and observe serial output after your edit.\n\n"
                "Current file:\n"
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
                print(f"Agent> [ERROR] LLM request failed: {e}")
                continue

            new_content = strip_code_fences(new_content)

            # 2) Write and commit
            print("Agent> Updating file...")
            msg = repo_manager.write_file(path, new_content)
            print(msg)

            try:
                subprocess.run(["git", "-C", repo_path, "add", path], check=False)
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

        if user_input.lower().startswith("echo "):
            print("Agent> " + user_input[5:])
            continue

        # Fallback (later: send to LLM)
        print("Agent> (unrecognized command) " + user_input)


if __name__ == "__main__":
    main()
