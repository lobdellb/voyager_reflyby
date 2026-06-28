import asyncio
from marimo._server.sessions import SessionManager
from marimo._server.model import SessionMode
from marimo._ast.app import App

app = App()
app._load_file("src/analysis/synthesis_3d_interactive_debugger.py")
for cell in app.cell_manager.cells():
    print(cell.code)
