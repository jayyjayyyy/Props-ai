import { Image } from "expo-image";
import { useState } from "react";
import { Text, View } from "react-native";

import { fonts, makeStyles } from "@/src/theme";

export function Avatar({ uri, label, size = 48 }: { uri?: string; label: string; size?: number }) {
  const styles = useStyles();
  const [failed, setFailed] = useState(false);
  const initials = label
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 3)
    .toUpperCase();
  return (
    <View style={[styles.wrap, { width: size, height: size, borderRadius: size / 2 }]}>
      {uri && !failed ? (
        <Image source={{ uri }} style={{ width: size, height: size }} contentFit="cover" onError={() => setFailed(true)} />
      ) : (
        <Text style={[styles.initials, { fontSize: size * 0.36 }]}>{initials}</Text>
      )}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  wrap: {
    backgroundColor: c.brandTertiary,
    alignItems: "center",
    justifyContent: "center",
    overflow: "hidden",
    borderWidth: 1,
    borderColor: c.borderStrong,
  },
  initials: { color: c.onBrandTertiary, fontFamily: fonts.display },
}));
