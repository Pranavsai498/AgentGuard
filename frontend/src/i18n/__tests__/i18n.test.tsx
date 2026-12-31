import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LanguageSelector } from "../../components/LanguageSelector";
import { ModeBadge } from "../../components/ModeBadge";
import i18n, { LANGUAGE_STORAGE_KEY, LOCALE_RESOURCES, setAppLanguage } from "../index";

const mockUpdateLanguage = vi.fn().mockResolvedValue(undefined);
let mockAccessToken: string | null = null;

vi.mock("../../contexts/AuthContext", () => ({
  useAuth: () => ({
    accessToken: mockAccessToken,
    updateLanguage: mockUpdateLanguage,
  }),
}));

function flattenKeys(obj: Record<string, unknown>, prefix = ""): string[] {
  const keys: string[] = [];
  for (const [k, v] of Object.entries(obj)) {
    const full = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) {
      keys.push(...flattenKeys(v as Record<string, unknown>, full));
    } else {
      keys.push(full);
    }
  }
  return keys.sort();
}

describe("Milestone 1 multilingual i18n foundation", () => {
  beforeEach(async () => {
    window.localStorage.clear();
    mockAccessToken = null;
    mockUpdateLanguage.mockClear();
    await setAppLanguage("en");
  });

  it("maintains exact key parity across en, te, hi, and ta locales", () => {
    const enKeys = flattenKeys(LOCALE_RESOURCES.en.translation as Record<string, unknown>);
    expect(flattenKeys(LOCALE_RESOURCES.te.translation as Record<string, unknown>)).toEqual(enKeys);
    expect(flattenKeys(LOCALE_RESOURCES.hi.translation as Record<string, unknown>)).toEqual(enKeys);
    expect(flattenKeys(LOCALE_RESOURCES.ta.translation as Record<string, unknown>)).toEqual(enKeys);
  });

  it("falls back cleanly to English when a key is missing", () => {
    expect(i18n.t("nonexistent.nested.key", { defaultValue: "Fallback value" })).toBe(
      "Fallback value",
    );
    expect(i18n.options.fallbackLng).toEqual(["en"]);
  });

  it("renders native script options, switches languages, updates html[lang], and persists", async () => {
    render(
      <div>
        <LanguageSelector />
        <ModeBadge mode="MOCK" />
      </div>,
    );

    const select = screen.getByLabelText("Select interface language") as HTMLSelectElement;
    expect(screen.getByRole("option", { name: "English" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "తెలుగు" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "हिन्दी" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "தமிழ்" })).toBeInTheDocument();

    fireEvent.change(select, { target: { value: "te" } });
    await waitFor(() => {
      expect(document.documentElement.lang).toBe("te");
      expect(window.localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("te");
    });
    expect(screen.getByText("MOCK · నిర్ణీతం")).toBeInTheDocument();

    fireEvent.change(select, { target: { value: "hi" } });
    await waitFor(() => expect(document.documentElement.lang).toBe("hi"));
    expect(screen.getByText("MOCK · निश्चित")).toBeInTheDocument();

    fireEvent.change(select, { target: { value: "ta" } });
    await waitFor(() => expect(document.documentElement.lang).toBe("ta"));
    expect(screen.getByText("MOCK · நிர்ணயிக்கப்பட்ட")).toBeInTheDocument();
  });

  it("syncs language preference to backend when authenticated", async () => {
    mockAccessToken = "fake-session-token";
    render(<LanguageSelector />);
    const select = screen.getByLabelText("Select interface language");
    fireEvent.change(select, { target: { value: "hi" } });
    await waitFor(() => {
      expect(mockUpdateLanguage).toHaveBeenCalledWith("hi");
    });
  });
});
