"""Write a valid .sdlc/testcases/<REQ>.md for tests that ship or run the PR check."""
import os
import re


def write_testcases(sdlc_root, rid):
    with open(os.path.join(sdlc_root, ".sdlc", "requirements", f"{rid}.md")) as f:
        acs = re.findall(r"^\s*-\s+\[[ xX]\]\s+(AC[\w.-]*)", f.read(), re.M) or ["AC1"]
    rows = [f"| TC{i} | {a} | positive | do the thing | it works | S1 |" for i, a in enumerate(acs, 1)]
    rows.append(f"| TC{len(rows) + 1} | {acs[0]} | negative | send bad input | an error is shown | manual |")
    p = os.path.join(sdlc_root, ".sdlc", "testcases", f"{rid}.md")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write("| ID | Criterion | Type | Steps | Expected result | Automated test |\n"
                "| --- | --- | --- | --- | --- | --- |\n" + "\n".join(rows) + "\n")
    return p
