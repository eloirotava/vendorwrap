# Examples

Three complete wrappers built with this method. Each keeps the vendor tree
untouched under `vendor/` and documents its patches and results.

| wrapper | vendor driver | tested on | archive |
|---|---|---|---|
| [ssv6051-wrapper](https://github.com/eloirotava/ssv6051-wrapper) | iComm SSV6051, 2016 (LibreELEC import) | S905X arm64 Linux 6.18; RK3229 arm Linux 6.18 | [doi:10.5281/zenodo.24569262](https://doi.org/10.5281/zenodo.24569262) |
| [ssv6x5x-wrapper](https://github.com/eloirotava/ssv6x5x-wrapper) | iComm SSV6256/SSV6006C, 2019 (SMAC.0000.1807.12) | RK3229 arm Linux 7.2 | [doi:10.5281/zenodo.24563730](https://doi.org/10.5281/zenodo.24563730) |
| [mali-utgard-wrapper](https://github.com/eloirotava/mali-utgard-wrapper) | ARM Mali-400/450 Utgard kernel driver r7p0-00rel1 | RK3229 arm Linux 7.2.8 (Mali-400 MP2); S905X arm64 Linux 6.18.38 (Mali-450 MP3) | [doi:10.5281/zenodo.24587964](https://doi.org/10.5281/zenodo.24587964) |

For comparison, the same chips are also covered by a clean-room rewrite,
[ssv6xxx](https://github.com/eloirotava/ssv6xxx)
([doi:10.5281/zenodo.24563728](https://doi.org/10.5281/zenodo.24563728)).
