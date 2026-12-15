# Join H3 Latents Advanced

Puts a latent made by *Extend H3 Latent Advanced* back between the clips it was made from, as one latent to decode as a unit.

## Inputs
- **new_latent**: the sampled result of the extend.
- **previous_latent** / **next_latent** *(optional)*: the same clips the extend used, connected the same way.
- **start_overlap** / **end_overlap**: connect the extend node's outputs of the same names.

## Outputs
- **samples**: the joined latent.
- **frames**: its length in pixel frames.

## How it joins

```
previous:  [ ............ | start_overlap ]
new:                      [ start_overlap | generated | end_overlap ]
next:                                                 [ end_overlap | ............ ]
joined:    [ previous ... |              new          | ... next ]
```

- **previous_latent** up to where its overlap begins: a 17n + 5 clip minus a 17k + 5 overlap leaves whole reels, a clean cut.
- **new_latent**, whole.
- **next_latent** from where its overlap ends. The new latent ends on next's own opening, kept exactly, so next simply carries on from there: its remaining latent frames follow the `[1][4]` they were made after.

The result is a valid 17n + 5 length, so it can be extended and joined again.

## Audio

Spliced the way *Join MiniMax H3 Latents* does it:

- **previous_latent's** audio runs to the instant its picture is cut, rounded to an audio latent frame: the same instant the extend took its audio from, so the new latent's sound carries straight on from it. If previous's audio ends before that instant, it's an error rather than a silent shift out of sync.
- **new_latent's** audio runs up to where it holds next's opening: the point its generated sound was made to lead into.
- **next_latent's** own audio follows from its start.

The track is trimmed to the length H3 pairs with the joined frame count, never padded: audio that ends early stays short.

## Errors
- An overlap off the 17n + 5 grid, or longer than its clip.
- A new latent too short to hold the overlaps, or a different size from the clips.
- Audio on some latents and not others, or with different channel layouts.
- previous_latent's audio ending before the cut.
