import subprocess

points = [
(1045,1307), # SLOT 3
(595,937),
(1245,1307), # SLOT 4
(595,937),
(1445,1307), # SLOT 5
(595,937),
(1616,1307), # SLOT 6
(595,937)
# (1816,1307), # SLOT 7
# (595,937)
#(2016,1307), # SLOT 8
#(595,937)
]

cmds = []

for _ in range(1):
    for x, y in points:
        cmds.append(f"input tap {x} {y}")

command = " ; ".join(cmds)

subprocess.run(["adb", "shell", command])