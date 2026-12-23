import subprocess
import sys

# auto_farm_bot.py passes the x of each hero card it found on the troop bar
cmds = []

for slot in sys.argv[1:]:
    cmds.append(f"input tap {slot} 1307")
    cmds.append("sleep 1")

if cmds:
    subprocess.run(["adb", "shell", " ; ".join(cmds)])
