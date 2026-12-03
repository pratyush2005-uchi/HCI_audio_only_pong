"""
Audio-only Pong player (eyes-free, hands-free).

How to Run:    
python3 pong-audio-host-do-not-edit.py
python3 pong-audio-player-no-aubio.py p1

Paddle: hum high = up, hum low = down, silence = stay.
!- ee sound counts as high pitch, uh or ah sound counts as low pitch

Ball: 
- each beep's note = where the ball is compared to your paddle (pentatonic, 50 px per note):
- higher note = ball is above you, lower = below, the further away the bigger the jump.
- A steady shimmer (no beeps) = the ball is level with your paddle: stay silent.
- Louder and faster beeps = the ball is coming closer to your side. 

Voice menu: start, easy, hard, insane, level, score, hello, commands (and tutorial, once,
            right after calibration). In the game: pause, score, power (big paddle).
"""

#All my imports
import pyaudio
import argparse
import time
import subprocess
from pythonosc import osc_server, dispatcher, udp_client
import threading
import numpy as np
from collections import deque #for multiple sound effects
import json
import queue
import os
from vosk import Model, KaldiRecognizer, SetLogLevel

'''
Game Connection Values
'''
host_ip = "127.0.0.1"
host_port_1 = 5005 #you are player 1 if you talk to this port
host_port_2 = 5006
player_1_port = 5007
player_2_port = 5008

player_ip = "127.0.0.1"
player_port = 0
host_port = 0

'''
Game Menu Values
'''
mode = ''
debug = False
quit = False
game_running = False
tutorial_available = False #only offered once: after calibration, until the first game or the tutorial ends
current_level = 1
tutorial_on = False #True while the tutorial runs
tutorial_ball = False #True while the pretend ball is beeping

'''
Game State Values
'''
WIDTH = 800.0
HEIGHT = 450.0
PADDLE_MIN = 1
PADDLE_MAX = 450
SR = 44100 #audio sample rate (samples per second)
CHUNK = 1024 #samples per mic reading

#starting values
ball_x = WIDTH/2
ball_y = HEIGHT/2 #ball starts in the center
paddle_y = HEIGHT/2 #paddle starts in the center

big_paddle_ready = False #powerup available
big_paddle = False #paddle size 25(False) or 100 px(True) 
paddle_moving = False #am I moving the paddle?
frozen = False #whether MY paddle is frozen
freeze_samples = 0 #how long I've been frozen

my_score = 0
their_score = 0

'''
Start of Main program
'''
if __name__ == '__main__' :
    parser = argparse.ArgumentParser(description='Program description')
    parser.add_argument('mode', help='host, player (ip & port required)')
    parser.add_argument('--host_ip', type=str, required=False)
    parser.add_argument('--player_ip', type=str, required=False)
    parser.add_argument('--debug', action='store_true', help='show debug info')
    args = parser.parse_args()
    print("> run as " + args.mode)
    mode = args.mode
    if (args.host_ip):
        host_ip = args.host_ip
    if (args.player_ip):
        player_ip = args.player_ip
    if (args.debug):
        debug = True

'''
GAME INFO
- functions receiving messages from host
'''
def is_me(n):
    #Host numbers players 1 = left (p1), 2 = right (p2)
    return (n == 1) == (mode == 'p1')

def on_receive_game(address, *args):
    global game_running, tutorial_available
    running = (args[0] == 1)
    if running:
        tutorial_available = False #once a game has started, no more tutorial
    if running != game_running:
        announce("Go" if running else "Paused")
    game_running = running
    #0: menu, 1: game starts

def on_receive_ball(address, *args):
    global ball_x, ball_y
    if tutorial_on: #the tutorial is driving a pretend ball
        return
    ball_x, ball_y = args[0], args[1]

def on_receive_paddle(address, *args):
    #print("> paddle position: (" + str(args[0]) + ", " + str(args[1]) + ")")
    pass

def on_receive_hitpaddle(address, *args):
    if frozen:
        return
    if is_me(args[0]):
        play(MY_HIT, MY_SIDE)
    else:
        play(THEIR_HIT, 1 - MY_SIDE)

def on_receive_ballout(address, *args):
    play(LOSE if is_me(args[0]) else WIN, 0.5)

def on_receive_ballbounce(address, *args):
    if frozen:
        return
    pan = min(max(ball_x / WIDTH, 0.0), 1.0) #tick comes from where the ball is
    play(TOP_TICK if args[0] == 1 else BOTTOM_TICK, pan)

def on_receive_scores(address, *args):
    global my_score, their_score
    my_score, their_score = (args[0], args[1]) if mode == 'p1' else (args[1], args[0])
    #host only sends this right after a point; wait for the win/lose jingle, then say the score
    threading.Timer(0.8, announce, [f"{my_score} to {their_score}"]).start()

def on_receive_level(address, *args):
    global current_level
    current_level = args[0]

def on_receive_powerup(address, *args):
    global frozen, big_paddle, big_paddle_ready, freeze_samples
    kind = args[0]
    me = 1 if mode == 'p1' else 2 #host: 1 & 3 are about p1, 2 & 4 about p2
    them = 3 - me
    frozen = kind == me
    big_paddle_ready = kind == me + 2
    if kind == 0: #whatever was active has ended
        big_paddle = False
    elif frozen:
        freeze_samples = 0
        announce("Freeze")
        for number, delay in (("3", 7), ("2", 8), ("1", 9)): #host unfreezes at 10 s
            threading.Timer(delay, countdown, [number]).start()
    elif kind == them:
        play(OPPONENT_FROZEN, 1 - MY_SIDE)
        announce("opponent frozen")
    elif big_paddle_ready:
        play(BIG_READY, MY_SIDE)
        announce("Big paddle. Say power.")
    #kind == them + 2 (opponent's big paddle): ignored on purpose

def countdown(number):
    if frozen: #skip if the freeze already ended
        announce(number)

def big_paddle_on(mine):
    global big_paddle, big_paddle_ready
    if mine:
        big_paddle = True
        big_paddle_ready = False
        announce("Big paddle on")

def on_receive_p1_bigpaddle(address, *args):
    big_paddle_on(mode == 'p1')

def on_receive_p2_bigpaddle(address, *args):
    big_paddle_on(mode == 'p2')

def on_receive_hi(address, *args):
    announce("Opponent says hi")

dispatcher_player = dispatcher.Dispatcher()
dispatcher_player.map("/hi", on_receive_hi)
dispatcher_player.map("/game", on_receive_game)
dispatcher_player.map("/ball", on_receive_ball)
dispatcher_player.map("/paddle", on_receive_paddle)
dispatcher_player.map("/ballout", on_receive_ballout)
dispatcher_player.map("/ballbounce", on_receive_ballbounce)
dispatcher_player.map("/hitpaddle", on_receive_hitpaddle)
dispatcher_player.map("/scores", on_receive_scores)
dispatcher_player.map("/level", on_receive_level)
dispatcher_player.map("/powerup", on_receive_powerup)
dispatcher_player.map("/p1bigpaddle", on_receive_p1_bigpaddle)
dispatcher_player.map("/p2bigpaddle", on_receive_p2_bigpaddle)

'''
Setup for Microphone input + Vosk speech model
'''
def volume_from_sound(frame):
    #Estimate volume of a frame of audio by Returning the RMS amplitude of the audio buffer (called frame in the argument).
    return np.sqrt(np.mean(frame**2))

#PyAudio object.
p = pyaudio.PyAudio()
#Open stream.
stream = p.open(format=pyaudio.paFloat32,
    channels=1, rate=SR, input=True,
    frames_per_buffer=CHUNK)
SetLogLevel(-1) #hide Vosk's startup logs
MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vosk-model-small-en-us-0.15")
model = Model(MODEL_PATH) #takes ~1 s to load

'''
Microphone to Paddle movement - up and down
'''
PADDLE_SPEEDS = {1: 350, 2: 420, 3: 700} #px/second for easy, hard, insane
sound_level = -40.0 #dB, set by calibrate()
split_pitch = 250.0 #Hz: hums above this go up, below go down; set by calibrate())
prev_chunk = np.zeros(CHUNK, dtype = np.float32)

def read_mic():
    #Returns loudness in dB of the newest CHUNK samples, the last 2048 samples for pitch
    global prev_chunk
    chunk = np.frombuffer(stream.read(CHUNK, exception_on_overflow=False), dtype=np.float32)
    window = np.concatenate((prev_chunk, chunk)) #longer window = more accurate low pitches
    prev_chunk = chunk
    return 20 * np.log10(volume_from_sound(chunk) + 1e-10), window

def hum_pitch(window):
    #Only searches humming range (70-500 Hz), which is my maximum range + a buffer. 
    w = window - np.mean(window)
    spec = np.fft.rfft(w, 2 * len(w))
    ac = np.fft.irfft(spec * np.conj(spec))[:len(w)]
    shortest, longest = int(SR / 500), int(SR / 70)
    lag = shortest + np.argmax(ac[shortest:longest])
    return SR / lag

def record(seconds):
    if stream.get_read_available(): #throw away audio recorded while "say" was talking
        stream.read(stream.get_read_available(), exception_on_overflow=False)
    return [read_mic() for _ in range(int(seconds * 43))] #SR / CHUNK - hardcoded to save computation

#this way the input for up and down is personalized to the player
def calibrate():
    global sound_level, split_pitch, tutorial_available
    subprocess.run(["say", "-r", "280", "Welcome to audio pong. You move your paddle by humming. "
                    "First, I will learn your voice."])
    while True:
        subprocess.run(["say", "-r", "280", "Stay silent"])
        quiet = np.median([db for db, _ in record(1.5)])
        subprocess.run(["say", "-r", "280", "Hum low"])
        low = record(2)
        subprocess.run(["say", "-r", "280", "Hum high"])
        high = record(2)

        hum_db = min(np.median([db for db, _ in low]), np.median([db for db, _ in high]))
        sound_level = quiet + 0.4 * (hum_db - quiet)          #gate sits closer to silence
        low_hz = np.median([hum_pitch(w) for db, w in low if db > sound_level] or [0])
        high_hz = np.median([hum_pitch(w) for db, w in high if db > sound_level] or [0])
        print(f"[calibration] quiet {quiet:.0f} dB, hum {hum_db:.0f} dB, low {low_hz:.0f} Hz, high {high_hz:.0f} Hz")

        if hum_db - quiet > 6 and low_hz > 0 and high_hz / low_hz > 1.19:   #1.19 = 3 semitones apart
            break
        subprocess.run(["say", "-r", "280", "Those hums were too close together. Again."])
    split_pitch = np.sqrt(low_hz * high_hz)                   #musical halfway point
    print(f"[calibration] sound above {sound_level:.0f} dB, split at {split_pitch:.0f} Hz")
    tutorial_available = True
    subprocess.run(["say", "-r", "280", "Ready. Say tutorial to learn how to play, or start to play. Say commands to hear the commands."])

ECHO_FILTER = True #set False to turn the echo filter off
def is_echo(pitch):
    #True if the mic is just hearing the ball note we're playing (or an octave of it).
    if not ECHO_FILTER or time.time() - out_note_time > 0.15:
        return False
    octaves = np.log2(pitch / out_note)
    return abs(octaves - round(octaves)) < 0.04 #within half a semitone of that note

speech_audio = queue.Queue()
#this is my main function for up and down movement
def sense_microphone():
    global paddle_y, paddle_moving
    calibrate()
    last = 0
    was_at_wall = False
    while not quit:
        db, window = read_mic()
        speech_audio.put(window[-CHUNK:])
        pitch = hum_pitch(window) if db >= sound_level else 0
        if pitch and is_echo(pitch):
            pitch = 0 #our own beep/shimmer leaking into the mic: ignore it
        if pitch == 0:
            now = 0 #silent: hold still
        elif pitch > split_pitch:
            now = -1 #high hum: up (host y grows downward)
        else:
            now = 1 #low hum: down
        direction = now if now == last else 0 #only move when two readings in a row agree
        last = now

        if frozen:
            direction = 0 #host ignores us while frozen, so don't pretend to move
        paddle_y = min(max(paddle_y + direction * PADDLE_SPEEDS[current_level] * CHUNK / SR, PADDLE_MIN), PADDLE_MAX)
        paddle_moving = direction != 0
        at_wall = paddle_y in (PADDLE_MIN, PADDLE_MAX)
        if at_wall and not was_at_wall:
            play(THUCK, MY_SIDE) #once per contact, not on repeat
        was_at_wall = at_wall
        if game_running:
            client.send_message('/setpaddle', int(paddle_y))
        if debug:
            print(f"dB {db:.0f}  pitch {pitch:5.0f}  dir {direction:+d}  paddle {paddle_y:.0f}")

'''
Microphone to Voice Commands (Vosk)
'''
LEVELS = ["easy", "hard", "insane"] #host levels 1, 2, 3
MENU_COMMANDS = ["start", "easy", "hard", "insane", "level", "score", "hello", "commands"]
TUTORIAL_COMMANDS = ["skip", "start"] #the only words while the tutorial runs
PLAY_COMMANDS = ["pause", "power", "score"] #the only words while game is on
COMMANDS = MENU_COMMANDS + PLAY_COMMANDS + ["tutorial", "skip"] #everything, for checking a heard word
#all of these were separated to reduce accidental triggering

HELP = ("Hum high to move up, hum low to move down, stay silent to hold. "
        "Commands: start, pause, easy, hard, insane, power, hello, score, level, commands.")

def run_command(word):
    print("[voice]", word)
    if tutorial_on and word not in TUTORIAL_COMMANDS:
        return
    if word == "start":
        client.send_message('/setgame', 1)
    elif word == "pause":
        client.send_message('/setgame', 0)
    elif word in LEVELS:
        client.send_message('/setlevel', LEVELS.index(word) + 1)
        announce(word)
    elif word == "power":
        if big_paddle_ready:
            client.send_message('/setbigpaddle', 0)
        else:
            play(NOPE, 0.5)
    elif word == "hello":
        client.send_message('/hi', 0)
        announce("Hi sent")
    elif word == "score":
        announce(f"{my_score} to {their_score}")
    elif word == "level":
        announce(LEVELS[current_level - 1])
    elif word == "commands":
        announce(HELP)
    elif word == "tutorial":
        if tutorial_available and not tutorial_on and not game_running:
            threading.Thread(target=run_tutorial, daemon=True).start()
    elif word == "skip":
        skip.set()

last_command_time = 0.0 #for the cooldown: one word can't fire twice - useful for power

def listen_for_commands():
    global last_command_time
    #One recognizer per word list
    menu_rec = KaldiRecognizer(model, SR, json.dumps(MENU_COMMANDS + ["[unk]"]))
    first_rec = KaldiRecognizer(model, SR, json.dumps(MENU_COMMANDS + ["tutorial", "[unk]"]))
    tutorial_rec = KaldiRecognizer(model, SR, json.dumps(TUTORIAL_COMMANDS + ["[unk]"]))
    play_rec = KaldiRecognizer(model, SR, json.dumps(PLAY_COMMANDS + ["[unk]"]))
    rec = menu_rec
    while not quit:
        if game_running:
            wanted = play_rec
        elif tutorial_on:
            wanted = tutorial_rec #only skip / start
        elif tutorial_available:
            wanted = first_rec #menu words + "tutorial", before the first game
        else:
            wanted = menu_rec
        if wanted is not rec: #state changed: switch word lists
            rec = wanted
            rec.Reset() #forget anything half-heard from before
        chunk = speech_audio.get() #waits for the next mic chunk
        data = (np.clip(chunk, -1, 1) * 32767).astype(np.int16).tobytes() #Vosk wants 16-bit
        if rec.AcceptWaveform(data):
            text = json.loads(rec.Result())["text"] #finished sentence
        else:
            text = json.loads(rec.PartialResult())["partial"] #still talking: best guess so far
        for word in text.split():
            if word in COMMANDS:
                rec.Reset() #start fresh for the next word
                if time.time() - last_command_time > 1.0: #ignore the tail
                    last_command_time = time.time()
                    run_command(word)
                break

'''
Audio Output engine:
- Ball beeps (note = ball height compared to my paddle) and the lined-up shimmer
- Sound effects (like bounces & hits)
- Spoken announcements
'''
PING_LEN = int(0.09 * SR) #each ball beep lasts 90 ms
STEP = 50 #px per note = width of the hit zone (+-25)
MAX_STEPS = 6 #6 steps = 300 px away; further than that uses the end notes
ROOT = 392.0 #G4 = the "lined up" note
PENTA = (0, 2, 4, 7, 9)#pentatonic scale, in semitones

def offset_to_freq(steps):
    #steps above (+) or below (-) my paddle -> a pentatonic note around ROOT.
    octave, degree = divmod(steps, 5)
    return ROOT * 2 ** ((12 * octave + PENTA[degree]) / 12)
MY_SIDE = 0.1 if mode == 'p1' else 0.9 #pan for sounds about me (my ear)

ball_phase = 0.0 #where each wave left off, so chunks join without clicks
since_ping = 0 #samples since the last ping started
shimmer_vol = 0.0 #steady "lined up" sound, faded so it doesn't click
out_note = 1.0 #the ball note playing right now (for the mic's echo filter)
out_note_time = 0.0 #when it last made sound

def tone(f_start, f_end, seconds, volume, wobble=0.0):
    #A short blip that glides from f_start to f_end Hz and dies away.
    t = np.arange(int(seconds * SR)) / SR
    freq = f_start * (f_end / f_start) ** (t / seconds) #pitch glide
    freq *= 1 + wobble * np.sin(2 * np.pi * 6 * t) #optional 6 Hz "wah-wah"
    wave = np.sin(2 * np.pi * np.cumsum(freq) / SR)
    fade = np.exp(-5 * t / seconds) #die away
    k = int(0.003 * SR)
    fade[:k] *= np.linspace(0, 1, k) #3 ms fade-in, so no click
    return wave * fade * volume

THUCK       = tone(160, 60, 0.08, 0.5)    #paddle hits top/bottom limit
MY_HIT      = tone(1100, 800, 0.06, 0.35) #bright tock: I hit it
THEIR_HIT   = tone(450, 320, 0.07, 0.35)  #dull tock: it's coming to me
TOP_TICK    = tone(2200, 2000, 0.03, 0.2) #ball bounced off the top
BOTTOM_TICK = tone(600, 550, 0.03, 0.25)  #ball bounced off the bottom
#point won: fast rising run + sparkle (C E G C, then high C)
WIN = np.concatenate([tone(f, f, 0.07, 0.8) for f in (523, 659, 784, 1047)]+[tone(2093, 2093, 0.4, 0.4)])
#point lost: slow sad slide down, last note wobbles
LOSE = np.concatenate([tone(f, f, 0.14, 0.8) for f in (392, 370, 349)]+[tone(330, 300, 0.45, 0.3, wobble=0.03)])
NOPE = np.concatenate((tone(330, 330, 0.12, 0.5), #"nuh"
                       np.zeros(int(0.06 * SR)),  #tiny gap
                       tone(247, 220, 0.2, 0.5))) #"uh" (lower, drooping)
BIG_READY = np.concatenate((tone(500, 1000, 0.1, 0.3), tone(700, 1400, 0.15, 0.3)))  #double "power-up" sweep
OPPONENT_FROZEN = tone(2600, 1300, 0.25, 0.2) #icy high swoop, plays on THEIR side
TICK = tone(1000, 900, 0.03, 0.2) #freeze clock tick
TICK_GAP = int(0.5 * SR) #two ticks per second

sfx_queue = deque() #sounds waiting to star
sfx_playing = [] #[samples, position] currently playing

def play(sound, pan):
    #Queue a sound effect. pan 0 = left ear, 1 = right ear.
    sfx_queue.append(np.column_stack((sound * np.sqrt(1 - pan), sound * np.sqrt(pan))))

def mix_sfx(n):
    #Add up the next n samples of every effect that's playing.
    out = np.zeros((n, 2))
    while sfx_queue:
        sfx_playing.append([sfx_queue.popleft(), 0])
    for sound in sfx_playing:
        part = sound[0][sound[1]:sound[1] + n]
        out[:len(part)] += part
        sound[1] += n
    sfx_playing[:] = [s for s in sfx_playing if s[1] < len(s[0])] #drop finished ones
    return out

speech = None
def announce(text):
    global speech
    if speech and speech.poll() is None:
        speech.terminate()
    speech = subprocess.Popen(["say", "-r", "280", text])

#The main ball beeping logic
def audio_callback(in_data, n, time_info, status):
    global ball_phase, since_ping, shimmer_vol, freeze_samples, out_note, out_note_time
    if not (game_running or tutorial_on):
        sfx_queue.clear()                                                
        sfx_playing.clear()                                              
        return (np.zeros((n, 2), dtype=np.float32).tobytes(), pyaudio.paContinue)
    if frozen: #frozen: silence everything except the freeze cues
        if freeze_samples % TICK_GAP < n: #true once every half second
            play(TICK, 0.5)
        freeze_samples += n
        return (np.tanh(0.8 * mix_sfx(n)).astype(np.float32).tobytes(), pyaudio.paContinue)
    s = np.arange(1, n + 1)
    x = min(max(ball_x / WIDTH, 0.0), 1.0)
    closeness = 1 - x if mode == 'p1' else x

    #BALL: one beep whose note says where the ball is compared to my paddle
    gap = int((0.45 - 0.33 * closeness) * SR) #450 ms far -> 120 ms near
    if since_ping >= gap:
        since_ping = 0
    age = since_ping + s
    since_ping += n
    zone = 100 if big_paddle else 25 #host's hit zone (half height)
    above = paddle_y - ball_y #positive means ball above me (y=0 is the top)
    lined_up = abs(above) <= zone
    if lined_up:
        steps = 0
        loud = 0.0 #no beeps, only shimmer
    else: #count steps from the edge of my paddle
        steps = int(np.sign(above)) * min(int((abs(above) - zone) // STEP) + 1, MAX_STEPS)
        loud = 0.10 + 0.32 * closeness ** 1.5 #louder as the ball comes to my side
    ph = ball_phase + 2 * np.pi * offset_to_freq(steps) * s / SR
    ball_phase = ph[-1] % (2 * np.pi)
    ping_shape = np.where(age < PING_LEN, np.sin(np.pi * age / PING_LEN) ** 2, 0.0)
    wave = np.sin(ph)
    if lined_up:
        wave = wave + 0.5 * np.sin(2 * ph) + 0.3 * np.sin(3 * ph) #sweet-spot sparkle
    shimmer_target = 0.25 if lined_up else 0.0
    shimmer = np.linspace(shimmer_vol, shimmer_target, n) #constant while lined up
    shimmer_vol = shimmer_target
    ball = wave * (ping_shape * loud + shimmer)
    if tutorial_on and not tutorial_ball:
        ball = 0.0 * ball #tutorial is talking: no ball
    if np.abs(ball).max() > 0.01: #ball is audible: tell the mic which note to ignore
        out_note, out_note_time = offset_to_freq(steps), time.time()

    #MIX
    r = 0.075 + 0.85 * x
    left = ball * np.sqrt(1 - r)
    right = ball * np.sqrt(r)
    out = np.tanh(0.8 * (np.column_stack((left, right)) + mix_sfx(n)))
    return (out.astype(np.float32).tobytes(), pyaudio.paContinue)

out_stream = p.open(format=pyaudio.paFloat32, channels=2, rate=SR, output=True,
                    frames_per_buffer=512, stream_callback=audio_callback)
out_stream.start_stream()

'''
Tutorial code
- launched when you say "tutorial" only at the start of the game (so no false triggers later)
'''
skip = threading.Event() #set by saying "skip"
NEAR_X = 80 if mode == 'p1' else WIDTH - 80 #ball right next to my paddle
FAR_X = WIDTH - NEAR_X #ball over at the opponent's side
FREEZE_TICKS = np.concatenate([np.concatenate((TICK, np.zeros(TICK_GAP - len(TICK)))) for _ in range(4)])

def tutorial_interrupted():
    return skip.is_set() or game_running or quit #"skip", "start", or quitting

def tell(text):
    #Speak, and wait until it's finished (stops early if interrupted)
    if tutorial_interrupted():
        return
    talk = subprocess.Popen(["say", "-r", "280", text])
    while talk.poll() is None:
        if tutorial_interrupted():
            talk.terminate()
        time.sleep(0.05)

def wait(seconds):
    end = time.time() + seconds
    while time.time() < end and not tutorial_interrupted():
        time.sleep(0.05)

def put_ball(y, x=NEAR_X):
    #Move the pretend ball and make it beep
    global ball_x, ball_y, tutorial_ball
    ball_x, ball_y = x, min(max(y, 0), HEIGHT)
    tutorial_ball = True

def mute():
    global tutorial_ball
    tutorial_ball = False

def lined_up_now():
    return abs(ball_y - paddle_y) <= 25

def step_beeps():
    global paddle_y
    paddle_y = HEIGHT / 2
    tell("Stay silent for this part. The ball beeps. A higher beep means the ball is above your paddle. "
         "A lower beep means it is below. The further away, the higher or lower.")
    for offset, words in ((-200, "Way above you."), (-60, "A little above."),
                          (60, "A little below."), (200, "Way below you.")):
        tell(words)
        put_ball(paddle_y + offset)
        wait(2.5)
        mute()
    tell("When the ball is level with your paddle, the beeps turn into a steady shimmer. "
         "That means you will hit it.")
    put_ball(paddle_y)
    wait(3)
    mute()

def step_distance():
    global ball_x
    tell("The beeps get louder and faster as the ball comes toward you.")
    put_ball(paddle_y - 80, FAR_X)
    start = time.time()
    while time.time() - start < 4 and not tutorial_interrupted():
        ball_x = FAR_X + (NEAR_X - FAR_X) * (time.time() - start) / 4
        time.sleep(0.02)
    mute()

def step_move():
    tell("Now you move. Hum high to go up, hum low to go down, and stay silent to stop. "
         "Find the shimmer, then go quiet.")
    for target in (90, 360, 200):
        put_ball(target)
        held_since = None
        got_it = False
        give_up = time.time() + 20
        while not tutorial_interrupted() and time.time() < give_up:
            if lined_up_now() and not paddle_moving:
                held_since = held_since or time.time()
                if time.time() - held_since > 1.0: #held still on it for 1 second
                    got_it = True
                    break
            else:
                held_since = None
            time.sleep(0.05)
        mute()
        if got_it:
            play(WIN, 0.5)
            wait(1)
            tell("Got it.")
        else:
            tell("Let's try another one.")

def step_incoming():
    tell("Now the ball comes toward you at one height. Its note stays the same until you move. "
         "Find the shimmer before it reaches you, then stay silent.")
    caught = 0
    for target in (120, 340, 260):
        tell("Here it comes.")
        start = time.time()
        while time.time() - start < 5 and not tutorial_interrupted(): #5 seconds across the court
            put_ball(target, FAR_X + (NEAR_X - FAR_X) * (time.time() - start) / 5)
            time.sleep(0.02)
        mute()
        if tutorial_interrupted():
            return
        if lined_up_now(): #where the paddle is when the ball arrives
            caught += 1
            play(MY_HIT, MY_SIDE)
            wait(0.2)
            play(WIN, 0.5)
        else:
            play(LOSE, 0.5)
        wait(1.5)
    tell(f"You caught {caught} of 3.")

def step_sounds():
    tour = [(MY_HIT, MY_SIDE, "You hit the ball."),
            (THEIR_HIT, 1 - MY_SIDE, "Your opponent hit the ball. It is coming to you."),
            (TOP_TICK, 0.5, "The ball bounced off the top wall."),
            (BOTTOM_TICK, 0.5, "The ball bounced off the bottom wall."),
            (THUCK, MY_SIDE, "Your paddle reached the edge of the court."),
            (WIN, 0.5, "You scored."),
            (LOSE, 0.5, "Your opponent scored."),
            (BIG_READY, MY_SIDE, "A big paddle is ready. Say power during the game to use it."),
            (NOPE, 0.5, "You said power, but there is no big paddle right now."),
            (OPPONENT_FROZEN, 1 - MY_SIDE, "Your opponent is frozen."),
            (FREEZE_TICKS, 0.5, "You are frozen. Everything goes quiet except this clock, "
                                "and a three, two, one countdown before you can move again.")]
    tell("Now the other sounds.")
    for sound, pan, words in tour:
        tell(words)
        if tutorial_interrupted():
            return
        play(sound, pan)
        wait(len(sound) / SR + 0.4)

def step_commands():
    tell("Voice commands. In the menu: start, easy, hard, insane, level, score, hello, and commands. "
         "During the game: pause, score, and power.")

def run_tutorial():
    global tutorial_on, tutorial_available, ball_x, ball_y
    tutorial_on = True
    skip.clear()
    tell("Tutorial. Say skip to skip a part, or start to play at any time.")
    for step in (step_beeps, step_distance, step_move, step_incoming, step_sounds, step_commands):
        skip.clear()
        step()
        if game_running or quit:
            break
    mute()
    tutorial_on = False
    tutorial_available = False #the tutorial runs only once
    ball_x, ball_y = WIDTH / 2, HEIGHT / 2 #put the real ball state back
    skip.clear()
    if not game_running:
        announce("Tutorial done. Say start to play.")

'''
OSC Connection - used to send messages to host
'''
if mode == 'p1':
    host_port = host_port_1
if mode == 'p2':
    host_port = host_port_2

if (mode == 'p1') or (mode == 'p2'):
    client = udp_client.SimpleUDPClient(host_ip, host_port)
    print("> connected to server at "+host_ip+":"+str(host_port))

#OSC thread
#Player OSC port
if mode == 'p1':
    player_port = player_1_port
if mode == 'p2':
    player_port = player_2_port

player_server = osc_server.ThreadingOSCUDPServer((player_ip, player_port), dispatcher_player)
player_server_thread = threading.Thread(target=player_server.serve_forever)
player_server_thread.daemon = True
player_server_thread.start()
#-------------------------------------#
client.send_message("/connect", player_ip)
#-------------------------------------#
#start the mic thread (paddle control + feeds Vosk)
microphone_thread = threading.Thread(target=sense_microphone, args=())
microphone_thread.daemon = True
microphone_thread.start()
#-------------------------------------#
speech_thread = threading.Thread(target=listen_for_commands, daemon=True)
speech_thread.start()
#MAIN LOOP
#manual input for debugging
#-------------------------------------#
while True:
    m = input("> send: ")
    cmd = m.split(' ')
    if len(cmd) == 2:
        client.send_message("/"+cmd[0], int(cmd[1]))
    if len(cmd) == 1:
        client.send_message("/"+cmd[0], 0)