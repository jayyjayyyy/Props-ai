import { useEffect } from "react";
import { Text, View } from "react-native";
import Animated, { useAnimatedProps, useSharedValue, withTiming, Easing } from "react-native-reanimated";
import Svg, { Circle } from "react-native-svg";

import { fonts, makeStyles, probColor, useTheme } from "@/src/theme";

const AnimatedCircle = Animated.createAnimatedComponent(Circle);

export function Gauge({ value, caption, size = 200 }: { value: number; caption: string; size?: number }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const stroke = 14;
  const r = (size - stroke) / 2;
  const circ = 2 * Math.PI * r;
  const progress = useSharedValue(0);

  useEffect(() => {
    progress.value = withTiming(value / 100, { duration: 900, easing: Easing.out(Easing.cubic) });
  }, [value, progress]);

  const animatedProps = useAnimatedProps(() => ({ strokeDashoffset: circ * (1 - progress.value) }));
  const color = probColor(colors, value);

  return (
    <View style={{ width: size, height: size }} testID="probability-gauge">
      <Svg width={size} height={size} style={{ transform: [{ rotate: "-90deg" }] }}>
        <Circle cx={size / 2} cy={size / 2} r={r} stroke={colors.surfaceTertiary} strokeWidth={stroke} fill="none" />
        <AnimatedCircle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          fill="none"
          strokeDasharray={`${circ} ${circ}`}
          animatedProps={animatedProps}
        />
      </Svg>
      <View style={styles.center} pointerEvents="none">
        <Text style={[styles.value, { color }]} testID="probability-value">
          {value.toFixed(1)}
          <Text style={styles.pct}>%</Text>
        </Text>
        <Text style={styles.caption}>{caption}</Text>
      </View>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  center: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0, alignItems: "center", justifyContent: "center" },
  value: { fontFamily: fonts.display, fontSize: 56, fontVariant: ["tabular-nums"] },
  pct: { fontSize: 28 },
  caption: { color: c.muted, fontSize: 12, letterSpacing: 1.2, textTransform: "uppercase", fontWeight: "700" },
}));
