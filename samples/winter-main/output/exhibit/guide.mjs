// ArtifactOrigin exhibit collection: winter
import {exhibitNames} from "./labels.mjs";
export function tourStops() {
  return ["entry", "textile", "stone"].map(
    (key, index) => ({key, order: index + 1, label: exhibitNames[key]}),
  );
}
