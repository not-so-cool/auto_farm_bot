import subprocess

points = [
(1396,255),
(1156,381),
(925,571),
(1075,765),
(1276,900),
(1466,1044),
(1909,990),
(2094,810),
(2182,630),
(2069,495),
(1780,287)
]

cmds = []

for _ in range(1):
    for x, y in points:
        cmds.append(f"input tap {x} {y}")

command = " ; ".join(cmds)

subprocess.run(["adb", "shell", command])