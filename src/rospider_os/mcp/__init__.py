"""The assistant's tools (section 12.4), a thin layer over rospider_client.

    python -m rospider_os.mcp        speaks MCP on standard input and output

The assistant's key comes in ROSPIDER_KEY. It opens nothing but what these tools need, and the guard refuses the rest:
no tool arms, clears a stop, turns off the motors, changes a setting or gives permission.
"""
