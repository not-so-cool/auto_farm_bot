import subprocess
import sys

points = [
#(1020,77)
# (707,310),
# (260,652),
# (595,937),
# (900,1150),
(2323,1140)
# (2620,937),
# (2958,658),
# (2521,322),
# (2136,40)
]

# auto_farm_bot.py passes these points back as x,y with the ones inside the red area moved out
if __name__ == "__main__" and sys.argv[1:]:
    points = [tuple(map(int, a.split(","))) for a in sys.argv[1:]]

cmds = []

for _ in range(1):
    for x, y in points:
        cmds.append(f"input tap {x} {y}")

command = " ; ".join(cmds)

if __name__ == "__main__":
    subprocess.run(["adb", "shell", command])
