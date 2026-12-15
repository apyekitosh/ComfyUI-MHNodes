# Extend H3 Latent Advanced

*Extend MiniMax H3 Latent*, to either side or both. The end of **previous_latent** opens the new latent, the start of **next_latent** closes it, both held fixed by a noise mask, and only the frames between them are generated.

- **previous_latent only**: continue a clip. The same as the simple node.
- **next_latent only**: lead *into* a clip: generate what comes before it.
- **both**: fill the gap between two clips.

## Inputs
- **previous_latent** / **next_latent** *(optional)*: at least one.
- **start_overlap**: frames kept from the end of previous_latent: 5, 22, 39... (17n + 5). Ignored without it.
- **end_overlap**: frames kept from the start of next_latent: 5, 22, 39... (17n + 5). Ignored without it.
- **length**: total frames of the new latent, the kept overlaps included: 5, 22, 39... (17n + 5).

## Outputs
- **latent**: the kept clips, masked, around the new frames. Sample it like any latent.
- **length** / **start_overlap** / **end_overlap**: the values actually used. Wired values snap **down** onto the grid, and an overlap can't be longer than its clip; a side not connected reports 0. Feed them to *Join H3 Latents Advanced*.

## Layout

```
new latent:  [ previous's last start_overlap ][ generated ][ next's first end_overlap ]
noise mask:    0  kept                          1             0  kept
```

In reels, with 22-frame overlaps on both sides:

```
[1][4][4][4][4] [1][4]  [4][4][4]  [1][4][4][4][4]×k  [1][4][4][4][4] [1][4]
╰──── previous's end ─╯ ╰ finishes ╯ ╰─ whole reels ─╯  ╰──── next's opening ────╯
                          its reel
```

- **The previous clip** ends partway into a reel (`[1][4]`), as every H3 clip does, and the generated frames start by finishing that reel.
- **The next clip's opening** starts on a reel boundary, and the frames that followed it in the original never affected it, so it is exact here too.

## Length

| Connected | Smallest length |
| --- | --- |
| both | start_overlap + end_overlap + **12** |
| one side | its overlap + **17** |

With both, the shortest bridge is the 12 frames that finish the previous clip's open reel; after that it grows in whole reels of 17. With one side there's no open reel to finish, so new frames come in whole reels from the start.

## Audio

Each kept clip's audio is kept from the same instant as its picture, to the nearest audio latent frame (40 a second against 24 video frames), and the rest of the track is generated. Both clips must have audio, or neither.

## Notes
- Kept latents are bit-identical to their clips; in the joined result, both clips come back intact.
- See *Extend MiniMax H3 Latent* for the masking approach compared with guides.
