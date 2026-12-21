# Growth
<!-- result: clover grew faster and taller -->

## Height over time

![Mean plant height in each species over the first 60 days.](figures/growth.svg)
*Mean height per species. Click the figure to enlarge it.*

Both species follow an S-shaped curve. A logistic model fits it well:

$$
h(t) = \frac{h_{\max}}{1 + e^{-r (t - t_0)}} \tag{2.1}
$$

where $h_{\max}$ is the final height, $r$ the growth rate and $t_0$ the day of fastest growth.

::: derivation Where the curve comes from
If growth is proportional both to the current height and to the room left to grow,
$h' = r h (1 - h / h_{\max})$. Separating variables and integrating gives (2.1).
:::

## Comparing the species

::::: cols
:::: col
### Clover

- reaches half its final height by day 30
- final height about 40 cm
::::
:::: col
### Rye grass

- reaches half its final height by day 38
- final height about 26 cm
::::
:::::

::: warning Small samples
With two plots per species, the difference in rates is suggestive, not conclusive. See
[the appendix](A_fitting.html) for how the curves were fitted.
:::
