"""
A hand-written reel (speculative decoding) to judge the stage's look and feel
before the script writer learns the action format. One beat per sentence, each
with a delivery note for the narrator (voice/qwen.py).

The first three beats are the hook: the video opens straight on them (the logo
comes at the end) and they stay clean; the roast-style jokes and mild swearing
start after that (rules in script/style.py).
"""

NUMBERS = ["0.12", "-3.4", "7.1", "0.9", "2.2", "-1.6", "5.0", "-0.7"]

BEATS = [
    # ---- hook: a claim, the stakes, a promise. No swearing here.
    {"say": "Right now, a computer chip that costs more than your car is sitting in a data centre, doing absolutely nothing.",
     "note": "Conspiratorial, then deadpan.",
     "do": [{"backdrop": "datacenter"},
            {"add": "giant", "kind": "character", "role": "robot", "size": "big", "label": "Big model",
             "mood": "tired", "pose": "shrug"},
            {"add": "price", "kind": "number", "value": "$30,000", "label": "One AI chip", "at": "left"}, {"slam": "price"}]},
    {"say": "And it's because of the way every chatbot on Earth writes its answers.",
     "note": "Intrigued, a bit accusatory.",
     "do": [{"remove": "price"}, {"set": "giant", "mood": "calm", "pose": "write", "prop": "pen"},
            {"add": "reply", "kind": "words", "words": ["The"], "label": "Your reply"},
            {"send": "word", "from": "giant", "to": "reply", "style": "fly", "words": ["The"]}]},
    {"say": "There's a sneaky trick that makes it two to three times faster. Same words. No catch.",
     "note": "Confident and punchy.",
     "do": [{"bigtext": "2-3x faster"}, {"set": "giant", "pose": "point", "mood": "excited", "prop": "none"}]},
    # ---- the problem
    {"say": "Here's the deal. It writes one word at a time. The. Cat. Sat. On. The. Riveting stuff.",
     "note": "Matter-of-fact, then mock-dramatic, then deadpan.",
     "do": [{"set": "reply", "words": ["The", "cat", "sat", "on", "the"]}, {"set": "giant", "pose": "write", "mood": "tired", "prop": "pen"},
            {"link": "giant", "to": "reply", "speed": "slow", "flow": "type"}, {"caption": "One word at a time"}]},
    {"say": "It's basically a thirty-thousand-dollar typewriter. Congrats humanity! We did it.",
     "note": "Deadpan sarcasm.",
     "do": [{"set": "giant", "mood": "proud", "pose": "celebrate", "prop": "trophy"}]},
    {"say": "And for every single word, it drags its entire damn brain out of memory.",
     "note": "Exasperated.",
     "do": [{"unlink": "giant", "to": "reply"}, {"set": "giant", "mood": "calm", "prop": "none"},
            {"add": "mem", "icon": "memory-stick", "label": "Memory", "at": "left"},
            {"send": "brain", "from": "mem", "to": "giant", "style": "haul", "label": "The whole model"}]},
    {"say": "Billions of numbers, hauled back and forth, again and again. This memory is so slow, it makes yo mama's Wi-Fi look like fibre.",
     "note": "Weary, then cocky and amused.",
     "do": [{"send": "numbers", "from": "mem", "to": "giant", "style": "stream", "words": NUMBERS},
            {"set": "giant", "mood": "worried", "pose": "shrug"}, {"caption": "Billions of numbers"}]},
    {"say": "The maths takes a blink. The memory takes forever. Like waiting for your dad to come back with the milk.",
     "note": "Bright, then fed up, then dry.",
     "do": [{"add": "race", "kind": "race", "label": "Who keeps up?",
             "lanes": [{"label": "Maths", "icon": "zap", "speed": 9}, {"label": "Memory", "icon": "memory-stick", "speed": 2}]},
            {"focus": "race"}, {"mood": "danger"}]},
    {"say": "So this ridiculously expensive chip spends most of its day sitting on its ass, waiting. Why'd the GPU go to therapy? Unresolved memory issues.",
     "note": "Annoyed, then cheesy and pleased with itself.",
     "do": [{"remove": "race"}, {"remove": "mem"}, {"focus": "giant"},
            {"set": "giant", "mood": "tired", "pose": "shrug", "prop": "coffee"}, {"caption": "Mostly waiting"}]},
    # ---- the fix
    {"say": "Enter speculative decoding, starring one tiny, over-caffeinated intern who will not shut up.",
     "note": "Playful reveal, smirking.",
     "do": [{"pan": True, "keep": ["giant"], "backdrop": "lab"}, {"mood": "calm"}, {"set": "giant", "prop": "none", "mood": "confused", "pose": "think"},
            {"add": "tiny", "kind": "character", "role": "robot", "size": "small", "label": "Small model",
             "mood": "excited", "pose": "wave", "prop": "coffee", "at": "left"}, {"slam": "tiny"}, {"caption": "Speculative decoding"}]},
    {"say": "The intern sprints ahead and guesses the next five words. Confidently. Way too confidently.",
     "note": "Upbeat, then dry.",
     "do": [{"add": "guess", "kind": "words", "words": ["mat", "and", "then", "it", "purred"], "label": "5 guesses", "after": "tiny"},
            {"link": "tiny", "to": "guess", "speed": "fast", "flow": "zap"}, {"set": "tiny", "pose": "point", "prop": "none"},
            {"set": "giant", "mood": "calm", "pose": "talk"}]},
    {"say": "Then the big model checks all five in a single pass, like a teacher with a red pen and zero patience.",
     "note": "Satisfied, a bit mean.",
     "do": [{"unlink": "tiny", "to": "guess"}, {"check": "guess", "marks": ["yes", "yes", "yes", "yes", "no"], "by": "giant"},
            {"set": "tiny", "mood": "worried", "pose": "talk"}]},
    {"say": "Four are right. They stay.",
     "note": "Brisk and approving.",
     "do": [{"set": "guess", "words": ["mat", "and", "then", "it"], "label": "Kept"},
            {"stamp": "guess", "mark": "yes"}, {"burst": "guess"}, {"set": "tiny", "mood": "happy", "pose": "celebrate"}]},
    {"say": "The fifth? Straight in the bin. Get that garbage out of here.",
     "note": "Mock-sad, then gleeful and aggressive.",
     "do": [{"add": "bin", "icon": "trash-2", "label": "Bin", "after": "guess"},
            {"send": "purred", "from": "guess", "to": "bin", "style": "throw", "words": ["purred"], "by": "giant"},
            {"set": "giant", "mood": "smug"}, {"set": "tiny", "mood": "shocked", "pose": "talk"}]},
    {"say": "Same answer, word for word, but two to three times faster.",
     "note": "Big, confident payoff.",
     "do": [{"remove": "guess"}, {"remove": "bin"},
            {"add": "gain", "kind": "bars", "label": "Speed", "values": [1, 2.5], "labels": ["before", "after"]},
            {"focus": "gain"}, {"mood": "success"}, {"bigtext": "2-3x faster"}]},
    {"say": "And the intern? Zero credit. Not even a thank-you. Welcome to the job market, kid.",
     "note": "Deadpan.",
     "do": [{"remove": "gain"}, {"focus": "all"}, {"set": "giant", "mood": "proud", "pose": "celebrate", "prop": "trophy"},
            {"burst": "giant"}, {"set": "tiny", "mood": "tired", "pose": "facepalm"}]},
]
