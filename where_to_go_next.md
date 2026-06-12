

# To finish the project

- Get the final word on image registration
    - Pick the best stack early fusion combination.
    - See how many failures there are.
    - Manually align if the number of them is low enough.
    - Figure out how to track the actual center of saturn by various means.
    - Lower the Spring value so it will move slower.
- Perfect the image brightness fixing.
    - Do some kind of thing where we analyze the brightness distribution in the region of the image which is Saturn vs not.
    - Have some kind of specle remover or at least something to avoid including spekles in the histogram used to scale brightness.
    - Do some thing where we make sure the brightness distributions match neighboring images, ie., the rendered brightness be roughly the same from one image to the next.
- Temporal scaling
    - The time between the images varies wildly which make the rate of movement difficult to understand or misleading.  We might re-space, repeat, throw-away some images to make the time scale more real.
- Combine neighboring images for color. Or avoid mixing images with different filters in a way which make it look jaring.
- Add music.
 