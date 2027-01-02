# Connect an assistant

An assistant is an AI program on your computer that can use tools, by a standard named MCP (Model Context Protocol). Connected to
the robot it can see through the camera, tell what the lidar measures, and **ask you** whether it may move the robot.
[All tools](../reference/assistant-tools.md).

While you allow it to move the robot it can also shut it down, and is told to do so only when a person asks. You then have to be at the robot to turn it on again.

It cannot clear a stop, turn off the motors, change settings, or give itself permission. The robot refuses that, whatever the
assistant tries.

## With the simulator

1. Start the simulator ([tutorial](../tutorials/simulator.md)). It prints a line that begins with `Assistant tools:`. The rest of
   that line is a command with two variables before it.
2. Enter this command in your assistant's program as a local MCP server. Many take it in this form; put in what your simulator printed:

   ```json
   {
     "mcpServers": {
       "robot": {
         "command": "/home/me/hexodus/bin/python",
         "args": ["-m", "rospider_os.mcp"],
         "env": {"HEXODUS_ADDRESS": "http://127.0.0.1:9412", "HEXODUS_KEY": "..."}
       }
     }
   }
   ```

3. Open the page, sign in, and let the robot stand up. Then ask the assistant to look around and to walk a little.

The page asks you, with the reason the assistant gave. Your permission lasts 10 minutes at most. It ends earlier when you take
control, press Stop, or the robot lies down. Address and key are new at every start of the simulator.

## With a robot

The assistant comes in over SSH, with a key of its own that opens these tools and nothing else.

1. Make a key for it, without a password: `ssh-keygen -t ed25519 -N "" -C assistant -f ~/.ssh/robot-assistant`
2. Put the content of `~/.ssh/robot-assistant.pub` into `assistant_key` in [the setup file](setup-file.md), and start the robot
   again. It must not be a key that is also in `ssh_keys`; the robot refuses that.
3. In your assistant's program:

   ```json
   {
     "mcpServers": {
       "robot": {
         "command": "ssh",
         "args": ["-i", "/home/me/.ssh/robot-assistant", "-o", "IdentitiesOnly=yes", "rospider-assistant@robot-7f3a.local"]
       }
     }
   }
   ```

4. Connect once by hand, so that your computer knows the robot:
   `ssh -i ~/.ssh/robot-assistant -o IdentitiesOnly=yes rospider-assistant@robot-7f3a.local`. When it waits without a word, it
   works. End it with Ctrl-C.

To take the access away, write `assistant_key = ""` and start the robot again.

**Keep your other keys away from it.** An assistant that can read your files can also read your own SSH key and your application keys, and
then has your rights.

**What was tried:** the tools and the permission, with the simulator. The way over SSH was tested in parts, and never with a robot
that moves.
