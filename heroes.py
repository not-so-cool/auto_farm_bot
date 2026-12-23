import subprocess
import sys

points = [(595,937)]  # where every hero is placed

# auto_farm_bot.py passes that point (x,y; moved if it is inside the red area) and then the x of each hero card
if __name__ == "__main__" and sys.argv[1:]:
    points = [tuple(map(int, sys.argv[1].split(",")))]

cmds = []

for slot in sys.argv[2:]:
    cmds.append(f"input tap {slot} 1307")
    cmds.append(f"input tap {points[0][0]} {points[0][1]}")

if cmds and __name__ == "__main__":
    subprocess.run(["adb", "shell", " ; ".join(cmds)])
