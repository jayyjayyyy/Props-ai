import Ionicons from "@react-native-vector-icons/ionicons";
import { useQuery } from "@tanstack/react-query";
import { FlatList, Modal, Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api } from "@/src/api";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

type Props = {
  visible: boolean;
  league: string;
  excludeId?: string;
  onClose: () => void;
  onPick: (team: { id: string; abbr: string } | null) => void;
};

export function OpponentPicker({ visible, league, excludeId, onClose, onPick }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const { data } = useQuery({ queryKey: ["teams", league], queryFn: () => api.teams(league), enabled: visible });

  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose} testID="opponent-picker-backdrop" />
      <View style={[styles.sheet, { paddingBottom: insets.bottom + spacing.md }]} testID="opponent-picker">
        <View style={styles.handle} />
        <View style={styles.head}>
          <Text style={styles.title}>Select opponent</Text>
          <Pressable testID="opponent-picker-close" onPress={onClose} hitSlop={12}>
            <Ionicons name="close" size={24} color={colors.onSurface} />
          </Pressable>
        </View>
        <FlatList
          data={(data ?? []).filter((t) => t.id !== excludeId)}
          keyExtractor={(t) => t.id}
          ListHeaderComponent={
            <Pressable testID="opponent-option-none" style={styles.row} onPress={() => onPick(null)}>
              <Text style={styles.muted}>No opponent (skip head-to-head check)</Text>
            </Pressable>
          }
          renderItem={({ item }) => (
            <Pressable testID={`opponent-option-${item.id}`} style={styles.row} onPress={() => onPick(item)}>
              <Text style={styles.abbr}>{item.abbr}</Text>
              <Text style={styles.name}>{item.name}</Text>
            </Pressable>
          )}
        />
      </View>
    </Modal>
  );
}

const useStyles = makeStyles((c) => ({
  backdrop: { flex: 1, backgroundColor: "rgba(0,0,0,0.6)" },
  sheet: { maxHeight: "75%", backgroundColor: c.surfaceSecondary, borderTopLeftRadius: radius.lg, borderTopRightRadius: radius.lg, borderTopWidth: 1, borderColor: c.border },
  handle: { alignSelf: "center", width: 40, height: 4, borderRadius: 2, backgroundColor: c.borderStrong, marginTop: spacing.sm },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", padding: spacing.lg },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 24 },
  row: { flexDirection: "row", gap: spacing.md, alignItems: "center", paddingHorizontal: spacing.lg, minHeight: 48, borderBottomWidth: 1, borderBottomColor: c.divider },
  abbr: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 18, width: 48 },
  name: { color: c.onSurface, fontSize: 15 },
  muted: { color: c.muted, fontSize: 14 },
}));
