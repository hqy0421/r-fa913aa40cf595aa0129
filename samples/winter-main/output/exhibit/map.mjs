// ArtifactOrigin exhibit collection: winter
import {galleryColors} from "./palette.mjs";
import {exhibitNames} from "./labels.mjs";
export function galleryMap() {
  return [
    {key: "entry", label: exhibitNames.entry, color: galleryColors.paper},
    {key: "textile", label: exhibitNames.textile, color: galleryColors.indigo},
  ];
}
