"""
Rewrites all BLIP-generated captions in processed/ with rich, accurate
descriptions matching the wcraft_anime aesthetic for LoRA training.

Run once after prepare_dataset.py:
    sd_env/venv/Scripts/python.exe sd_env/lora/fix_captions.py
"""

from pathlib import Path

PROCESSED_DIR = Path(__file__).resolve().parent / "processed"

# Maps source filename stem -> rich caption
# Format: wcraft_anime style, [character + prop], [environment + mood], anime style, vibrant colors, cinematic
CAPTIONS = {
    "file_0000000009207208b41db8f5cae3d5a9": "wcraft_anime style, a dark-haired woman wielding twin blood-stained daggers lunging forward, crimson slash arcs cutting through shadow, dark shattered stone corridor behind her, anime style, vibrant colors, cinematic",
    "file_0000000011a8720b86cf37446abcfa3c": "wcraft_anime style, a silver-haired woman standing beside a towering cracked grandfather clock in a cursed dark forest, glowing Roman numerals floating in the air, dense mist and dead trees surrounding her, anime style, vibrant colors, cinematic",
    "file_0000000012b8720989086074d9d78e1f": "wcraft_anime style, a dark-haired woman in a torn captain's coat and tricorn hat standing on the prow of a phantom ghost ship, stormy black ocean with crashing waves and lightning behind her, anime style, vibrant colors, cinematic",
    "file_000000002000720899f76e7be79c5222": "wcraft_anime style, a white-haired woman in a dark thorny gown standing at the edge of a cliff, windswept hair flowing wildly, crimson moonlit sky and gothic ruins crumbling behind her, anime style, vibrant colors, cinematic",
    "file_000000002238720b9f9ded9d1c7a1283": "wcraft_anime style, a silver-haired woman in a tattered black dress sitting cross-legged in a ring of glowing red candles on cracked stone flooring, dark ruined cathedral walls around her, anime style, vibrant colors, cinematic",
    "file_00000000254471f8a086f6e6456b1f92": "wcraft_anime style, a pale purple-haired woman in a flowing white ethereal gown surrounded by shattered floating mirrors and drifting white petals, soft violet light casting long shadows, anime style, vibrant colors, cinematic",
    "file_0000000025f8720b911e5386868f9e0d": "wcraft_anime style, a dark violet-haired woman in a deep purple velvet gown standing in a moonlit gothic garden, thorned black rose arches framing her, a crimson full moon above, anime style, vibrant colors, cinematic",
    "file_0000000027d4720b918d8fcf06e5ea23": "wcraft_anime style, a silver-haired woman in a purple and black lace gown kneeling on the floor of a ruined church, scattered violet rose petals and dim candlelight around her, cracked stained glass above, anime style, vibrant colors, cinematic",
    "file_000000002fa072089e47ddc3ebab3b62": "wcraft_anime style, a dark-haired woman in torn cyber armor crouching on a rain-slicked rooftop, fractured holographic advertisements and a sprawling neon megacity glowing far below her, anime style, vibrant colors, cinematic",
    "file_00000000321472088ce01ba5fb6036c6": "wcraft_anime style, a silver-haired woman in a sleek black leather jacket leaning against a matte black sports car, underground parking garage with glowing neon strip lights and oil-slicked concrete floor, anime style, vibrant colors, cinematic",
    "file_00000000335c720bb2d1bbd3ab7a285d": "wcraft_anime style, a dark-haired woman drenched in crimson rain standing in a flooded ruined street, blood-red puddles reflecting a shattered burning city skyline, anguished expression, anime style, vibrant colors, cinematic",
    "file_00000000397c71faa9fc5b0258f7a877": "wcraft_anime style, a white-haired woman in ornate dark battle armor standing triumphantly on a crumbling stone altar, fog-filled valley and jagged dark mountains stretching behind her, anime style, vibrant colors, cinematic",
    "file_000000003e68720b8db150d445ecac8e": "wcraft_anime style, a blue-haired woman kneeling in a shallow glowing river, crystalline turquoise water rippling around her body, ancient mossy stone ruins and golden fireflies surrounding her, anime style, vibrant colors, cinematic",
    "file_0000000040e071fa9edd19209167f2d5": "wcraft_anime style, a red-haired woman in scorched tactical gear striding through a blazing inferno, burning building silhouette collapsing behind her and falling embers swirling around her, anime style, vibrant colors, cinematic",
    "file_0000000042d8720881ec3e5b9424a2ef": "wcraft_anime style, a red-haired woman in a deep crimson backless gown standing in a field of dark withered roses, twilight amber and blood-red sky stretching behind her, anime style, vibrant colors, cinematic",
    "file_00000000470c71f8807d8977ca212710": "wcraft_anime style, a silver-haired woman half-submerged in a dark glowing ocean, bioluminescent blue waves cresting around her outstretched arms, vast starlit sky overhead, anime style, vibrant colors, cinematic",
    "file_000000004798720ba0d00b6e4db88974": "wcraft_anime style, a dark-haired woman in a flowing blood-red gown standing on a crumbling stone bridge over a black abyss, crimson fog swirling below, dead trees flanking her, anime style, vibrant colors, cinematic",
    "file_000000004a7871f8b87691298269d402": "wcraft_anime style, a pale-haired woman in a tattered gothic black dress perched on a moss-covered stone sarcophagus, dark overgrown cemetery with iron gates and mist behind her, anime style, vibrant colors, cinematic",
    "file_000000004ad07208a03def2d3dffc888": "wcraft_anime style, a blue-haired woman in a translucent sapphire gown sitting on submerged rocks, deep dark ocean with shifting shafts of turquoise light around her, anime style, vibrant colors, cinematic",
    "file_000000004f907207b72da9a8d5e58e1f": "wcraft_anime style, a white-haired woman in a strappy dark corset dress standing confidently in a shadowy gothic throne room, black rose garlands and heavy chains draped on the walls behind her, anime style, vibrant colors, cinematic",
    "file_00000000587471faa3c3facde9c4ef3b": "wcraft_anime style, a pale-haired woman in a dark emerald gown standing in a cursed black forest, glowing green fungi and ghostly wisps of light floating around her, anime style, vibrant colors, cinematic",
    "file_000000005a8c7208901e4f82f1630a35": "wcraft_anime style, a silver-haired woman lying on a mossy forest floor surrounded by scattered dark red petals, shafts of golden light filtering through massive ancient trees above her, serene but eerie atmosphere, anime style, vibrant colors, cinematic",
    "file_000000005e3c71fa979454801d8dfdf2": "wcraft_anime style, a dark-haired woman in a form-fitting thorn-laced black dress standing at the iron gates of a ruined gothic mansion, crimson ivy and black roses climbing the walls behind her, anime style, vibrant colors, cinematic",
    "file_00000000610c720ba593f3da905f8448": "wcraft_anime style, a silver-haired samurai woman in tattered dark armor holding a blood-stained katana at her side, ancient overgrown bamboo forest with crimson leaves drifting down around her, anime style, vibrant colors, cinematic",
    "file_00000000685c71f8a9d519d7520ea992": "wcraft_anime style, a white-haired woman with flowing windswept hair standing on a cracked obsidian plain, dark stormy sky with crackling lightning arcing overhead, anime style, vibrant colors, cinematic",
    "file_0000000078907207915cf0824da3c118": "wcraft_anime style, a silver-haired angel woman in a white battle dress with massive torn white wings kneeling in a ruined cathedral, broken stained glass raining down, golden light piercing through the destruction, anime style, vibrant colors, cinematic",
    "file_000000007c08720894ac057bb4227e8e": "wcraft_anime style, a red-haired woman in a shredded black lace dress standing at the edge of a burning city district, fire and ash raining around her silhouette, distant explosions lighting the sky, anime style, vibrant colors, cinematic",
    "file_00000000865c7208a94cfccf6ace05aa": "wcraft_anime style, a crimson-haired woman in a low-cut black velvet gown standing in a dimly lit baroque ballroom, shattered chandeliers hanging above and melted candles lining the walls, anime style, vibrant colors, cinematic",
    "file_00000000874c720baf6906aba9c222f9": "wcraft_anime style, a black-haired woman in a dark Victorian coat cradling a black cat with glowing red eyes, foggy cobblestone alley with flickering gas lamps glowing behind her, anime style, vibrant colors, cinematic",
    "file_000000009338720b8548d3669f77ab4d": "wcraft_anime style, a dark-haired woman in a shredded jade dress walking through a haunted forest, crimson fireflies swirling around her body, gnarled trees with blood-red leaves closing in around her, anime style, vibrant colors, cinematic",
    "file_0000000097dc71faa8fca9e2cc4c91c1": "wcraft_anime style, a dark-haired woman in torn tactical gear with a blood-smeared face clutching a weathered backpack, scorched post-apocalyptic wasteland with charred ruins stretching behind her, anime style, vibrant colors, cinematic",
    "file_00000000999c720b83bcaf5a9b405916": "wcraft_anime style, a pink-haired woman in a pastel corset dress standing on a glowing neon-lit urban rooftop at night, sprawling city skyline blazing with lights behind her, anime style, vibrant colors, cinematic",
    "file_0000000099dc720bacb4adced114af44": "wcraft_anime style, a pale-haired woman in a soaked dark green silk gown standing in a heavy downpour on a flooded stone plaza, lightning illuminating gothic cathedral spires looming behind her, anime style, vibrant colors, cinematic",
    "file_000000009ad871f88f6ddb56f170502a": "wcraft_anime style, a pink-haired woman in a dusty rose ruffled dress sitting on a moss-covered boulder at the edge of a cliff, sunset sky bleeding deep orange and violet purple behind her, anime style, vibrant colors, cinematic",
    "file_00000000a5d471f89d3c19feafd07747": "wcraft_anime style, a white-haired woman in a chrome bodysuit standing in the center of a towering cyberpunk city, massive holographic panels and flying vehicles moving through the glowing night sky around her, anime style, vibrant colors, cinematic",
    "file_00000000a6107208b241a1183ddc7b33": "wcraft_anime style, a dark-haired woman in a form-fitting black tactical suit aiming a sleek handgun, rain-soaked neon-lit city alley with glowing puddle reflections beneath her feet, anime style, vibrant colors, cinematic",
    "file_00000000a63872089171894407e647b5": "wcraft_anime style, a silver-haired woman in torn urban combat armor holding a heavy pistol, bombed-out ruins and smoldering rubble surrounding her under a blood-red apocalyptic sky, anime style, vibrant colors, cinematic",
    "file_00000000a69871fabe97b4f9c7553bfb": "wcraft_anime style, a blue-haired woman in a glowing cyberpunk jacket standing at a crowded neon night market, holograms and kanji signs reflected in the rain-slicked pavement around her feet, anime style, vibrant colors, cinematic",
    "file_00000000ac60720bb3b7e7b1692e9533": "wcraft_anime style, a pale-haired woman standing at the edge of a cursed red-lit forest, blood-red glowing runes carved into ancient trees, eerie crimson ground mist swirling at her feet, anime style, vibrant colors, cinematic",
    "file_00000000b3b8720789934425c74b849f": "wcraft_anime style, a dark-haired woman with large black feathered wings seated on a decayed stone throne, tattered dark curtains and pale moonlight filtering through broken arched windows behind her, anime style, vibrant colors, cinematic",
    "file_00000000b40c71faba5136a292de19d4": "wcraft_anime style, a red-haired woman in scorched flame-resistant armor standing inside a roaring pillar of orange fire, scorched earth and burning ruins stretching behind her in every direction, anime style, vibrant colors, cinematic",
    "file_00000000b5c071f8a9972c40d95cb3a2": "wcraft_anime style, a white-haired woman in a flowing black kimono standing on a moonlit rooftop, glowing paper lanterns drifting upward into a deep starlit night sky around her, anime style, vibrant colors, cinematic",
    "file_00000000b6e4720b95ff34fd7ea5093d": "wcraft_anime style, a dark-haired woman in a torn dark outfit sitting on a broken gravestone, moonlit foggy cemetery with withered leafless trees and iron fences stretching behind her, anime style, vibrant colors, cinematic",
    "file_00000000b79071fab37cce8472beadb9": "wcraft_anime style, a silver-haired woman in a pristine white feather-trimmed gown standing at the edge of a frozen mirror-like lake, soft snow falling around her, pale blue winter sky overhead, anime style, vibrant colors, cinematic",
    "file_00000000bce871faae361bdb7e7394c4": "wcraft_anime style, a pale-haired woman in a structured dark corset dress standing before a tall gilded mirror, reflections of crimson roses and dim candlelight filling the ornate gothic chamber around her, anime style, vibrant colors, cinematic",
    "file_00000000c184720888feba13adad50dd": "wcraft_anime style, a white-haired woman in dark battle armor with a long flowing black cape standing on a cliff edge, stormy twilight sky with rolling dark clouds and lightning behind her, anime style, vibrant colors, cinematic",
    "file_00000000c978720b8524872a75025e63": "wcraft_anime style, a black-haired woman in a dark dress consumed by licking red and orange flames, charred gothic cathedral silhouette crumbling and burning embers raining behind her, anime style, vibrant colors, cinematic",
    "file_00000000ca5071fab7a1b936e7076cef": "wcraft_anime style, a dark-haired woman with deep crimson roses woven into her hair sitting in a gothic greenhouse, walls of black and red roses surrounding her, ornate stained glass windows letting in dim red light above, anime style, vibrant colors, cinematic",
    "file_00000000cbf47208a9b9bd3b7bffcfaa": "wcraft_anime style, a pale-haired woman in a luminous deep blue silk gown reclining on a crumbling stone castle bed, silver moonlight filtering through tall narrow stone windows, dust and petals drifting in the air, anime style, vibrant colors, cinematic",
    "file_00000000cc7c72088fba0fda89d17d44": "wcraft_anime style, a white-haired woman standing in a devastated crimson wasteland, blood-soaked cracked earth beneath her and a fractured dark sky above, glowing red arcane runes etched into the ground surrounding her, anime style, vibrant colors, cinematic",
    "file_00000000ccb871fab1bd02fbc74d056c": "wcraft_anime style, a silver-haired woman in dark athletic shorts and a cropped top holding blood-wrapped boxing bandages, dim underground fighting gym with red neon lighting and chain-link fencing behind her, anime style, vibrant colors, cinematic",
    "file_00000000ccf0720b9487a50ea6784aff": "wcraft_anime style, a dark-haired woman in a deep forest-green velvet gown standing beside an enormous ancient tree in a dark enchanted woodland, soft bioluminescent mushrooms glowing at her feet, anime style, vibrant colors, cinematic",
    "file_00000000ce607207963c646b84bc8d42": "wcraft_anime style, a silver-haired woman in a sleek black rider jacket seated on a matte black motorcycle on a wet urban highway at night, long light streaks trailing in the wet asphalt behind her, anime style, vibrant colors, cinematic",
    "file_00000000cef071f8901bfd91ab848990": "wcraft_anime style, a pale silver-haired woman in a dark tattered cloak standing on a windswept barren hill, massive dark storm clouds churning overhead and black grass bending in the gale around her, anime style, vibrant colors, cinematic",
    "file_00000000e080720bb3d1ba44de82a567": "wcraft_anime style, a dark-haired woman in a floor-length blood-red gown standing on the grand steps of a ruined gothic cathedral, crimson rose petals swirling violently in the wind around her, anime style, vibrant colors, cinematic",
    "file_00000000e0c0720898674701734c0552": "wcraft_anime style, a silver-haired woman in ornate dark armor splattered with fresh crimson blood, standing victorious on a battlefield strewn with fallen enemies and burning war banners, anime style, vibrant colors, cinematic",
    "file_00000000e56c720b9d4757f13bd9fbc8": "wcraft_anime style, a pale-haired woman in a form-fitting black dress seated on a dark stone throne, shadow tendrils creeping across the floor and faint glowing red eyes watching from the darkness behind her, anime style, vibrant colors, cinematic",
    "file_00000000f5c071fab435a21341026fae": "wcraft_anime style, a bubblegum pink-haired woman in dark streetwear sitting on a rooftop ledge at dusk, warm sunset light painting the city skyline gold and rose behind her, anime style, vibrant colors, cinematic",
    "file_00000000f6c87207bd0405393c76abb6": "wcraft_anime style, a silver-haired woman in a pure white flowing gown standing in a vast field of white flowers under a pale glowing full moon, serene and ethereal night atmosphere surrounding her, anime style, vibrant colors, cinematic",
    "file_00000000fb0c71f88166ffde9e2f1ea9": "wcraft_anime style, a dark-haired woman in a thorn-laced black dress walking through a cursed forest bathed in deep crimson light, glowing red will-o-wisps trailing her path, twisted dark trees closing in around her, anime style, vibrant colors, cinematic",
}


def main():
    txt_files = list(PROCESSED_DIR.glob("*.txt"))
    updated = 0
    skipped = 0

    for txt_path in sorted(txt_files):
        stem = txt_path.stem
        if stem in CAPTIONS:
            txt_path.write_text(CAPTIONS[stem], encoding="utf-8")
            print(f"  Updated: {txt_path.name}")
            updated += 1
        else:
            print(f"  No caption defined for: {txt_path.name} (skipped)")
            skipped += 1

    print(f"\nDone. Updated {updated}, skipped {skipped}.")


if __name__ == "__main__":
    main()
