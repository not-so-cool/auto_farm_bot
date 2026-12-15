import subprocess

points = [
(1045,1307),  #slot 3
(1245,1307), #slot 4
(1445,1307), #slot 5
(1616,1307)  #slot 6
#(1816,1307)   #slot 7
#(1809,1293), #temp
]

cmds = []

for _ in range(1):
    for x, y in points:
        cmds.append(f"input tap {x} {y}")
        cmds.append("sleep 0.3")

command = " ; ".join(cmds)

subprocess.run(["adb", "shell", command])