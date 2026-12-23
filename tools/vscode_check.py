# %% [markdown]
# # VS Code check
# Run the cells (Run Cell above each `# %%`). You should see an interactive plotly chart.

# %%
import plotly.graph_objects as go

from qlab.paths import workspace_root

fig = go.Figure(go.Scatter(x=[1, 2, 3, 4], y=[1, 3, 2, 4], mode="lines+markers"))
fig.update_layout(title="qlab VS Code check: if you see this chart, the setup works")
out = workspace_root() / "reports" / "vscode_check.html"
fig.write_html(str(out))
print("saved", out)

# %%
fig
