# HCI_audio_only_pong
Project 3 for HCI class with Professor Pedro Lopes


**Logistics:**
My System: MacOS
Uses the system 'say' command 

To set up the terminal
```bash
brew install portaudio                 # needed by PyAudio
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

I also used the Vosk model for offline speech recognition. To use it:
Download the offline speech model and unzip it **next to the player file**, so the folder
`vosk-model-small-en-us-0.15/` sits beside `pong-audio-player-no-aubio.py`:
https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip

To run the game:
```bash
python pong-audio-host-do-not-edit.py
python pong-audio-player-no-aubio.py p1        # or p2 for the right side
```

**The Actual Game:**
- Play using headphones to keep the system audio from affecting input.

1. Starts with Calibration: hum low and high. These will be used to move the paddle. 
   Saying ee and uh also seem to work if you don't want to hum. Staying silent keeps the paddle still. 
2. You can say **"tutorial"** for a ~2.5 min guided tour (offered only once, before the first game), or **"start"** to play.

3. The game mechanic is as follows:
- The ball makes a pulsing sound based on a musical meter (the y-axis is divided into regions with different tones)
- The pulses are high-pitched when the ball is above the paddle and low-pitched when the ball is below the paddle
- As the ball approaches you, the pulses get faster and louder, and vice versa for the ball moving away from you
- When the paddle and ball are aligned (overlap in y-coordinate), there's a constant shimmer sound (doesn't pulse). This tells you that you're locked onto the ball right now.
- There are also many intuitive sounds for the ball hitting the top of bottom of the screen, and hitting your or your opponent's paddle.
- There's a jingle sound when you win a point and a sad sound when you lose a point. (inspired by the Korok sound in Zelda BOTW, and PacMan sound - but no copyright violation, just a poor imitation)
- There's a little nuh-uh when you try to use a power when its not available
- when you or your opponent is frozen, the system will announce it
- The system will also announce any other relevant information as and when needed

4. Here's a list of the commands you can say to the system:
- MENU_COMMANDS = ["start", "easy", "hard", "insane", "level", "score", "hello", "commands"]
- TUTORIAL_COMMANDS = ["skip", "start"] 
- PLAY_COMMANDS = ["pause", "power", "score"]

**AI Statement:**
- I did end up using AI in this assignment.
- All the design choices for the game are mine - I can explain how I tested many different ideas and why I decided on these ones. 
- But I did need help with the code towards the end due to time pressure, as I needed to quickly cycle through ideas and fix hiccups with libraries I wasn't familiar with. I also used AI for coding the tutorial at the end, but that code is fairly simple, and it was mostly to save time. I can explain why I set up the tutorial this way.
- I understand that AI use isn't recommended. I'm sorry; I realize that I could've relied less on AI if I had managed my time better.
