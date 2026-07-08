
# When working on this codebase

- Always utilize `uv run` to run the active CLI or testing tools. 
- `invoke` replaces Makefiles. Each time new functionality is created, it should go in invoke's tasks.md. 
- uv, invoke, and pre-commit are installed system-wide
- use pre-commit to auto run ruff, pytest, common sense things (no big files, json and yaml is valid, etc), pytest-cov
- We will use Marimo notebook for diagnostics.
- Write tests as a matter of course.

# Files layout

- Caching for heavy files should go directly in `data/cache/, types of files should usually have their own directory.
- Tests go in tests/
- Scratch files you are using to do AI stuff goes in scratch/ which is in .gitignore
- All marimo notebooks go in src/analysis/
- The pipeline itself goes in src/voyager_flyby
- Do not read any files in ./retired unless specifically instructed to do so.


# Some requirements

- Tasks written into tasks.py (for invoke) shoud assure that their dependencies are run.


# How to record what we do

I'm going to keep my build attempts in ./turns/{ turn number}/. Each of these directories will have a few files.  Most notably a build.md file which says what I want to accomplish. It will sometimes reference the build file from a previous turn, that way it's clear what prior intentions were and what has already been built. The goal is to, as we go, cook up a specification which can be used to do a full rebuild at some point.  

The workflow will be something like:

1. I write a build.md file (which possibly references a build.md file in a prior ./turns/# directory).
2. I ask you to read, and restate with light detail if you think it's important, and also a list of unresolve questions or under-specified functionality. Also design problems. 
3. I will edit what you have done to answer the questions and we'll do 2,3,3,2,3 until we're statisfied.
4. I will ask you to write a plan.md file, which I will read and we may iterrate on that.
5. You build. 
6. You run tests until it all works and fix until it all works.
