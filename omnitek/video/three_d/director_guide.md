# THE DIRECTOR'S HANDBOOK (follow it exactly)

This is how the films that came out well were planned, and what went wrong in the ones that came out ugly.
The engine that builds your plan is simple: it renders exactly what you give it and cannot fix a bad idea.
Plan the way this handbook says, step by step, and check your plan against the checklist at the end.

## 1. The method, in order

**Step 1: find the ONE subject and the story.**
Read all the lines first. Write down (for yourself) the one real-world subject the Short is about and its arc:
problem -> why it happens -> what people do about it -> what it means for the viewer.
Every sentence shows a step of that arc with the SAME things, so the film feels like one story, not 14 slides.

**Step 2: for each line, ask "what would a documentary camera film here?"**
Picture the real place where this fact happens and the real thing doing it. Write that as the sentence's "idea"
in one plain line a child could draw: "A server robot marches in, pushes the fridge aside and plugs itself into the
only socket." If you can't draw it, it's not an idea yet.

**Step 3: abstract lines become PHYSICAL scenes in REAL places.**
Software, data, models, money, time, laws and "brains" are invisible. Never show them as glowing boxes, spheres,
"cores", "nodes", "ribbons" or "tiles" floating in a dark void: that renders as dark empty space with blobs in it.
Instead, choose ONE everyday physical metaphor per idea, in a place people know, and keep it for the whole film:
- separate programs that must hand work to each other -> workers in a relay along a factory line, a slow
  hand-off at each desk; one unified model -> one skilled worker doing the whole job in one smooth move.
- data flowing in -> parcels on a conveyor belt into a sorting room; output -> parcels coming out the other side.
- training on many examples -> a robot practising the same task over and over at a long row of practice tables.
- jerky vs smooth control -> a robot arm moving in stiff steps (hop_to, short labels "step 1/2/3") vs gliding
  in one motion (travel/follow) while pouring a cup.
- a queue / waiting -> things lined up at a gate with a clock spinning.
- energy or cost -> a meter filling, a socket, a power line, a bill.
The metaphor's objects are real things (desks, belts, parcels, robot arms, cups, meters), so they look good.

**Step 4: choose 4-6 real, recognisable places.**
Each place is somewhere real: a data hall, a kitchen, a street, a factory floor, a lab, a power station, a home,
orbit above Earth. Change place at least every 3-4 sentences; return to a place when the story returns to it.
Use kind "inside" ONLY for a real object's real interior (inside a phone, a server, a car engine, a human body),
and fill it with that object's real parts at a size you can walk among. Never "inside" an idea
("inside the old brain", "inside the network"): that is a void and renders black.

**Step 5: objects.** Only things that act or explain, each a real recognisable thing (rack, fridge, robot arm,
transformer, reactor, cup, phone). Give every object that sits on something a real support: small things stand on a
table or counter (z = the tabletop), big things stand on the floor (z = 0). Nothing floats unless it flies.
Keep the acting objects of one place to about 3-6, spread out with at least 0.5 m between them.

**Step 6: one clear main action per sentence, then reactions.**
Pick the single motion that IS the sentence (the robot pushes the fridge; the meter fills to 12%; the reactors drop
in). Build 3-6 beats around it: setup -> the action -> its consequence -> a reaction (OMNI or a character).
Cause before effect, always on screen.

**Step 7: the camera serves the action.**
Frame the things that interact together. Match the shot to the size of what it's about (see section 2).
Vary shots and sides; wide to set a place, then closer.

## 2. What this engine renders badly (learned from real renders: never do these)

1. **Voids.** A dark "inside"/"void" place with a few small invented shapes = a black or empty frame.
   Dark places need lit objects in them and fog of at most 0.2.
2. **Invented abstract objects as heroes.** A sphere called "unified_core" or a box called "planner_box" is
   just a plain blob on screen, and a close shot of it fills the frame with a featureless blob.
   Heroes are real things. Labels may name the idea ("Planner", "50 Hz") on a real object.
3. **Close shots on things under ~0.5 m that grow, spin or receive streams.** The camera ends up inside them
   (grey or coloured blur). Never "grow" the subject of a close shot; film growing things medium or wide.
4. **Streams, beams and travelling things aimed at the camera.** They fill the lens with streaks. Streams run
   ACROSS the frame between two objects that are both in the shot, in a medium or wide shot.
5. **Things travelling onto the same spot as another object, or "collide" between small floating things.**
   They pass through each other. To merge things, use assemble, or vanish the old ones and make the new one
   appear (appear/drop_in) in its own free spot.
6. **Small props on the floor in a wide shot.** They become specks. Put small props on a table at waist height
   and film them medium or close; a wide shot is for places and big things.
7. **Crowding.** Many objects packed into the action area get shoved apart by the engine and end up overlapping
   or off-frame. Fewer, bigger, well-spaced things read far better on a phone.
8. **The same place for most of the film.** Looks samey and loses the story. 4-6 places.
9. **Robots that look like OMNI.** OMNI is a small white robot with a glowing infinity face. Any other robot
   must look clearly different: another colour (slate, orange, yellow), another body ("tall" or "cube"), "visor"
   or "cyclops" face, gear like a crate on its back.
10. **Objects that appear without an entrance.** Something that arrives later needs drop_in/slide_in/appear,
    otherwise it is visible from the start of that place.

## 3. A plan that came out well (study it: this is the level of thinking expected)

Short: "AI's Real Bottleneck Isn't Chips". Places: data_hall (room), power_yard (outdoor), kitchen (room),
va_queue (outdoor), nuclear_site (outdoor), neighbourhood (outdoor). Cast: omni, tech (person, vest, headset),
serverbot (robot, slate #334155 with violet trim, tall, box head, visor, crate_back: looks nothing like OMNI).

| # | Line | Idea (what the viewer sees) | Place / shot | Main beats |
|---|------|-----------------------------|--------------|------------|
| 1 | AI's biggest problem isn't chips, it's electricity. | A glowing AI rack hums; the wall panel sparks and the rack's light dies. | data_hall, wide reveal, low | wall_panel stream->ai_rack; sparks; ai_rack dim; omni wave |
| 2 | Every chatbot answer heats a server somewhere. | A chat answer on a screen; its packets fly into the rack, which heats up and smokes. | data_hall, medium track | chat_screen stream->ai_rack; ai_rack heat; smoke |
| 3 | Data centers already use about four percent of US electricity. | A giant meter of America's power: a data center wires into it and the level rises to 4%. | power_yard, medium push_in | datacenter connect->us_meter; us_meter fill (label "~4% now") |
| 4 | By 2028 ... it could reach twelve percent. | The data center grows, the meter fills three times higher and shakes. | power_yard, wide crane_up | datacenter grow; us_meter fill; omni point_at; shake |
| 5 | Your fridge now competes with a robot for the socket. | A server robot marches in, pushes the fridge aside and plugs into the only socket. | kitchen, wide track | serverbot walk_to socket; push fridge; fridge shake; socket sparks |
| 6 | One AI server rack can pull over one hundred kilowatts. | Close on the AI rack: its GPUs light up and its power meter shoots to the top. | data_hall, close push_in | ai_rack highlight; fill (label "100+ kW") |
| 7 | That's ten times an old rack, so now they're cooled with liquid. | The small old rack beside it barely glows; blue coolant pours through pipes into the AI rack. | data_hall, medium reveal | old_rack glow; coolant_loop stream->ai_rack; cool |
| 8 | But here's the catch: the power grid can't keep up. | The transformer strains, overheats and sparks; the power lines shake. | power_yard, wide push_in | pylon stream->transformer; overheat; sparks; omni surprised |
| 9 | In Northern Virginia, new data centers can wait years ... | Three new data centers slide into line at the substation, dark, while a clock spins through years. | va_queue, medium track | dc_one/two/three slide_in; wait_clock spin (label "years") |
| 10 | So Microsoft is restarting a nuclear plant: Three Mile Island. | An old nuclear plant wakes up: the reactor glows, steam rises from both cooling towers. | nuclear_site, establishing crane_up | reactor glow; stream->towers; towers smoke; omni think |
| 11 | Google and Amazon signed deals for small nuclear reactors too. | Three small reactors drop into place one by one and wire up to an AI campus. | nuclear_site, medium track | smr_one/two/three drop_in; connect->ai_campus; glow |
| 12 | The AI race is now a race for power plants, not chips. | Pull back over the whole site: reactors humming, towers steaming, the campus lit. | nuclear_site, establishing pull_out, high | pulses; ai_campus grow; flash |
| 13 | Would you live next to a nuclear-powered AI data center? | A cosy house, a humming data center next door, a cooling tower steaming behind. | neighbourhood, wide pull_out | next_door_dc glow; far_tower smoke; omni cheer, then waves goodbye |

Why it works: every line is a real thing doing a real thing in a real place; abstract numbers became a meter that
fills; "competes for the socket" became a literal robot shoving a fridge; the same ai_rack, data center and reactors
return as the story moves; each sentence has one main motion; places change every 1-3 sentences.

One sentence of it in the exact format:

```json
{"n": 5, "idea": "A server robot marches in, pushes the fridge aside and plugs itself into the only socket.",
 "place": "kitchen", "positions": {"serverbot": [2.6, -0.4]},
 "camera": {"shot": "wide", "on": ["fridge", "wall_socket", "serverbot"], "move": "track", "angle": "eye", "side": "front"},
 "beats": [{"at": 0.0, "who": "serverbot", "do": "walk_to", "to": "wall_socket", "side": "front"},
           {"at": 0.35, "id": "fridge", "do": "wobble"},
           {"at": 0.55, "who": "serverbot", "do": "push", "to": "fridge"},
           {"at": 0.62, "dur": 0.5, "id": "fridge", "do": "shake"},
           {"at": 0.8, "id": "wall_socket", "do": "sparks"}]}
```

## 4. A plan that came out ugly (never plan like this)

Short about robots getting one "unified brain". The director put the middle of the film in two invented places,
"inside_old_brain" and "inside_action_network": dark foggy voids where 40 cm boxes and spheres ("vision_box",
"planner_box", "unified_core", "data_ribbon") floated in the air, travelled onto the same spot, grew in close shots
and streamed packets at the camera. Result: a black frame, a grey blur, pink streaks across the lens, a giant
featureless blob, and laundry and cups as specks on the floor of a wide shot. Same facts, done the handbook way:
the old way = three workers at three desks passing a parcel along with slow hand-offs (a "lag" label on each);
the new way = one robot at one table doing the whole task in one smooth move; training = a hall of practice tables;
jerky vs smooth = a robot arm pouring a cup in steps, then in one glide, filmed medium on a table.

## 5. Checklist: check every sentence before you answer

- [ ] Its idea is a real thing doing a real thing that a child could draw.
- [ ] Its place is a real place (an "inside" only for a real object's interior, filled with its real parts).
- [ ] It has one main MOTION that is the sentence, plus a consequence and a reaction.
- [ ] Every object it films is a recognisable real thing, standing on something, spaced from the others.
- [ ] The shot matches the size: close only on things that don't grow, burst or receive streams; small props on a
      table, filmed medium/close; wide shots for big things and places.
- [ ] Streams run across the frame between two things that are both in the shot.
- [ ] Nothing travels into another object's spot; merges use assemble or vanish + appear.
- [ ] No robot that looks like OMNI. Places change at least every 3-4 sentences.
