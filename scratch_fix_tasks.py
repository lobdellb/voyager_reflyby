with open("tasks.py", "r") as f:
    content = f.read()

replacements = [
    ("@task(name=\"analyze.flag-bad-images\")", "@task(name=\"analyze-flag-bad-images\")"),
    ("@task(name=\"analyze.centering\")", "@task(name=\"analyze-centering\")"),
    ("@task(name=\"analyze.centering-revised\")", "@task(name=\"analyze-centering-revised\")"),
    ("@task(name=\"analyze.histograms\")", "@task(name=\"analyze-histograms\")"),
    ("@task(name=\"analyze.normalization\")", "@task(name=\"analyze-normalization\")"),
    ("@task(name=\"analyze.temporal-stabilization\")", "@task(name=\"analyze-temporal-stabilization\")"),
    ("@task(name=\"analyze.all\")", "@task(name=\"analyze-all\")"),
    ("@task(name=\"export.centered-normalized\")", "@task(name=\"export-centered-normalized\")"),
]

for old, new in replacements:
    content = content.replace(old, new)

with open("tasks.py", "w") as f:
    f.write(content)
