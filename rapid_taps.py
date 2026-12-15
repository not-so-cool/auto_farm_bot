import subprocess

points = [
(1020,77),
(707,310),
(260,652),
(595,937),
(900,1150),
(2323,1140),
(2620,937),
(2958,658),
(2521,322),
(1020,77),
(900,1150),
(2136,40)
]

cmds = []

for _ in range(6):
    for x, y in points:
        cmds.append(f"input tap {x} {y}")

command = " ; ".join(cmds)

subprocess.run(["adb", "shell", command])