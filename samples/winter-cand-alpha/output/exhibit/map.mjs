// ArtifactOrigin exhibit collection: winter
import {galleryColors} from "./palette.mjs";
import {exhibitNames} from "./labels.mjs";
export function galleryMap() {
  return [
    {key: "entry", label: exhibitNames.entry, color: galleryColors.paper},
    {key: "garden", label: "晨光庭院", color: galleryColors.moss},
    {key: "stone", label: exhibitNames.stone, color: galleryColors.clay},
  ];
}
