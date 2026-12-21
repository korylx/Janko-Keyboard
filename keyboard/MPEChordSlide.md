The objective of this current spec is to add slide between chords using MPE, expanding upon the existing functionality. This means a smooth legato transition between notes in a chord, sliding every note individually at the same time.

The bend can be thought of as a HE supported legato. The idea is, in stepwise form:

First, one chord is pressed down, and sustained using sustain (space usually.) 

Second, before another chord is pressed, the "chord slide" key is pressed all the way down. The chord slide key is a key that is mapped explicitly in the keyboard map tab of the settings. There should be no default value; this should need to be turned on. There should be a preset called "legato chord MPE slide" that is not the default. It will map the chord slide key to right shift. Note: this should be supported both in HE and non HE mode. I'll elaborate on the behaviours for these two in both modes.

Non-HE mode: the key simply needs to be pressed all the way down. There is no velocity; it's not an HE key. When it is pressed all the way down, the original sustained chord stays all the way down. Only when it's released, can the bend start.

HE mode: the key must be pressed ALL THE WAY down to activate the beginning of the MPE bend. If it's not pressed all the way down, it never activates this mode. It's crucial, then, that by default the HE for the key is set to have a reasonable deadzone and that there's a bit of room (perhaps 5%) at the bottom of the key's range where it sends 100%. 

Crucially, at this second step, no notes can be held down. If another chord is played while the curent chord was sustained, nothing happens. If the current chord is simply held down, not sustained, nothing happens. Only if the current chord is sustained, but not actively held down can it enter the third phase. 

Third, another chord is played, after the chord slide key is pressed. This then activates the MPE bend. The idea is, the MPE bend modulates between the two chords smoothly. In HE mode, the bend changes as the chord slide key is released from it's fully held down position at step two. No bend happens when the key is held down all the way, and it gradually bends to the target chord (held down now) until it finally simply plays the target chord when the key is released completely. In non-HE mode, the bend still starts when the key is released. But, instead of a controllable curve, it just MPE slides to the next chord over a duration specified in the settings. So, in order: chord (or just note) pressed, chord sustained, chord released (sustain still held), chord slide key pressed all the way down, chord slide key gradually released, which is then mapped to how the MPE slides. When notes are pressed during a valid MPE slide, they don't register as new notes; they're simply ignored and treated as input for the MPE slide. 

That's it, for the end user's experience. However, there's some logic needed in how to actually decide which notes are bend to which other notes. For example, if a C major chord is pressed, and then an E major chord is pressed, which notes bend to which notes? Does the E stay in it's place and not bend at all, since it's already in the right place? or does the E bend to the C and bend the whole chord up?

The answer is that notes bend in order of their relative position; NOT THEIR PROXIMITY TO THE TARGET. The lowest note in the first chord bends to the lowest note in the second. The second lowest note in the first chord bends to the second lowest note in the second chord. And so on. If the number of notes in the first chord is greater than that of the second, the lower ones are assigned notes, and the higher ones ignore the slide and stop sounding. 

If the number of notes in the second chord is greater than the first, they should appear to "branch". That is, for example, if there's a bend from C major to C major 7, then C, E, and G would remain the same. But there would be another note that would start at G, and bend up to G. It should still work in order of lowest relative note to loewst relative note. But when it reaches the highest note in the origin chord, for which there are multiple notes in the target chord, it should branch all of those notes from that highest note. So: If I wanted to map from C maj (C, E, G) to D min 9 (D, F, A, C, E), the mappings are as follows:

C -> D (justification: lowest to lowest)
E -> F (Justification: second lowest to second lowest)
G-> A (Justification: third lowest to third lowest)
G -> C (Justification: we're out of lower chord notes; branch the highest one)
G -> E (Justification: we're out of lower chord notes; branch the highest one)

All of these bends happen at the same time and finish according to HE or release time, depending on mode set in settings.

All MPE note bends should finish at the same point (when the HE key is released or, in non MPE mode, when the duration ends. So the rate of bend is not constant, since some bends are larger than others, but the time is the same between simulataneous chord bends)

This means that there can be an arbitrary number of higher notes mapped to the highest note of the origin chord. 

It's come to my attention that there is an MPE per note pitch bend build into the MPE protocol. I'm not sure if this supported directly as per note pitch bend in most synths. Perhaps we should write a test script to see if it does: can I simply send per note MPE pitch bend to surge XT? seems the only way is to try. The MPE spec specifically says it is supported.

The MPE spec says: 
C.I Handling Pitch Bend in MPE
The Manager Channel and the Member channels may have different Pitch Bend Sensitivities.
The total Pitch Bend for a note should be the sum of the Pitch Bend for the Member Channel and the
Pitch Bend of the Manager channel.
Because Pitch Bend may span across multiple semitones, Pitch Bend should be linear across the
sensitivity range.
C.2 Message
The RPN 0 message for a Manager or Member Channel is used to set Pitch Bend Sensitivity.
MSB
00
LSB
00
Function
Pitch Bend Sensitivity RPN
Message Format: (OxBn øx65 exem rexBn øx64 exø€) [OxBn øx06 csensitivitY>]
Where n - MIDI Channel Number:
And sensitivity +/- the range of Pitch Bend in semitones
C.3 Equations for Senders
If an MPE controller sends Pitch Bend on a Member Channel or Manager Channel in a pitch-precise way
dependent on the active Pitch Bend Sensitivity, it could calculate the data in the following way. Note that this is
purposefully asymmetrical with the equations for Receivers described below due to the neutral Pitch Bend value
being 8192, resulting in the upwards range being different from the downwards range.
With pbSensemember the +/- range of Pitch Bend in semitones and pbMem the Pitch Bend in
semitones for the Member Channel, the Pitch Bend value for the Member Channel is pbVaImem:
pbVaIMem * 8192 / pbSensemember) + 8192, 16383)
With pbSensemanager the +/- range of Pitch Bend in semitones and pbMan the Pitch Bend in
semitones for the Manager Channel, the Pitch Bend value for the Manager Channel is pbVaIMan:
pbVaIMan * 8192 / pbSenseman) + 8192, 16383)



Test script first?
Lines 35–65 suggest testing whether Surge XT responds to per-note MPE Pitch Bend (0xE0 on channels 2–16, default ±48 semitone MPE range). Should I create a small standalone Windows probe script (e.g., test_mpe_bend_probe.py) to verify Surge XT handles two simultaneous opposite bends before we wire the full feature?

Yes; do that exactly before going any further.

Presets UI in Remap Keys:
Right now key_remaps.py only has default_key_remaps() and a Reset button. Should I add a Preset selector in the Remap Keys tab with:

Default (current defaults, no chord_slide key mapped)
Legato chord MPE slide (adds Right Shift → chord_slide)?

Yes; also add a create preset button and allow user to name presets. Save presets to file. No need for an explicit "load presets"; it should just take from the ones in whatever folder is used.


Order of releasing Chord 1 vs pressing Chord Slide (Step 2):
If you hold Chord Slide down before releasing Chord 1's keys (while sustain is held), and then release Chord 1 before pressing Chord 2, should that still arm the slide—or must Chord 1 already be physically released before pressing Chord Slide?

My original response made it sounds like it wouldn't, but I've changed my mind after thinking about it. If, and only if, chord slide is held all the way down, it should act like a custom sustain. You're proposing the order: Chord 1 -> -> sustain -> chord slide key ->release chord 1 -> play chord 2

I think that should work, but the sustain shouldn't even be necessary. Another valid chain:

Chord 1 -> chord slide key (functions as sustain) -> release chord 1 -> play chord 2.

Sustain & end-of-slide behavior:

What happens if you release Space (sustain) before or during the slide? Cancel the slide and silence sustained notes immediately?

Per above answer, the chord slide key now functions as a sustain until pressed up. It shouldn't be a CC sustain though; it should just be binary sustain on/off, no need for half pedalling. Two cases:

Space released before slide and after keys release: nothing happens; no slide

Space released during slide: slide continues and is not cut off until the slide is fully released.


When the slide reaches 100% (Chord Slide fully released): should the bent voices stay sounding seamlessly without re-attacking (note_on), and then note_off when you release the corresponding Chord 2 key (or sustain)?

Yes; exactly that. Individual notes can still be unpressed during the slide and set note off, along with after the slide. Sustain keeps the target chord on even when target chod is reached.

If len(Chord 1) > len(Chord 2) (extra higher notes in Chord 1): should those higher notes stop sounding as soon as Chord 2 is pressed / slide starts, or only after the slide finishes?

Apologies for the inconsistency. I've changed my mind: they should do the reverse of len target > len origin. They should diverge towards the higher notes. 

So: D min 9 -> C maj does exactly the opposition of C maj -> D min 9.

d-> C
F -> E
A -> G
C -> G
E -> G

Branching (len(Chord 2) > len(Chord 1)):
In MIDI/MPE, each channel can only bend to one pitch at a time. To branch G → A, G → C, G → E, the extra G → C and G → E voices need their own MPE channels, meaning a note_on at G (same pitch, new MPE voice) right when the slide starts, then bending each independently to C and E. Does that match what you want?

No, correct me if I'm wrong, but most synths don't support multiple voices at the same pitch. In the example, there should be 3 new note ons, each with different pitches (A, C, E). They should each start with enough corresponding bend to start them at G, and they should each bend up or down to their target pitches. 

HE bidirectional vs one-way & Non-HE duration:

In HE mode, if you release Chord Slide halfway and press it back down, should the pitch bend smoothly follow your finger back toward Chord 1 (continuous 0..1 crossfader), or lock once release starts?

Smoothly follow your finger back toward Chord 1 (continuous 0..1 crossfader)

In Non-HE mode, what default slide duration (e.g. 250 ms) and range (e.g. 50–2000 ms) do you want in Settings?

300 ms.

What MPE Pitch Bend Range should we assume (Surge XT's default is ±48 semitones; should we make that configurable in Settings, e.g. 48 default)?

48 for now; i'll test with more different synths to see if it should be configurable.



