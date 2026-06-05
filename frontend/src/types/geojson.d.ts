declare namespace GeoJSON {
  interface Geometry {
    type: string;
    coordinates: any;
  }

  interface Feature {
    type: "Feature";
    geometry: Geometry;
    properties: Record<string, any> | null;
    id?: string | number;
  }

  interface FeatureCollection {
    type: "FeatureCollection";
    features: Feature[];
  }
}

