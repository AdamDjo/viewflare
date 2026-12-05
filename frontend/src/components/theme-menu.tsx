import { Monitor, Moon, Sun } from 'lucide-react'

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { SidebarMenuButton } from '@/components/ui/sidebar'
import { usePalette, useTheme, useTitleStyle, type Palette, type ThemeChoice, type TitleStyle } from '@/lib/theme'

const MODES: { value: ThemeChoice; label: string; icon: typeof Sun }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'Match system', icon: Monitor },
]

// Swatches show each palette's accent; the values match index.css.
const PALETTES: { value: Palette; label: string; swatch: string }[] = [
  { value: 'marigold', label: 'Marigold', swatch: 'oklch(0.845 0.155 82)' },
  { value: 'ocean', label: 'Ocean', swatch: 'oklch(0.72 0.12 238)' },
  { value: 'sage', label: 'Sage', swatch: 'oklch(0.76 0.1 152)' },
  { value: 'slate', label: 'Slate', swatch: 'oklch(0.62 0.02 258)' },
]

const TITLE_STYLES: { value: TitleStyle; label: string }[] = [
  { value: 'poster', label: 'Poster' },
  { value: 'plain', label: 'Plain' },
]

export function ThemeMenu() {
  const { choice, setTheme } = useTheme()
  const { palette, setPalette } = usePalette()
  const { titleStyle, setTitleStyle } = useTitleStyle()
  const mode = MODES.find((item) => item.value === choice) ?? MODES[2]

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <SidebarMenuButton tooltip="Appearance">
          <mode.icon />
          <span>Appearance</span>
        </SidebarMenuButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" className="w-52">
        <DropdownMenuLabel>Mode</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={choice} onValueChange={(value) => setTheme(value as ThemeChoice)}>
          {MODES.map((item) => (
            <DropdownMenuRadioItem key={item.value} value={item.value}>
              <item.icon />
              {item.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>

        <DropdownMenuSeparator />
        <DropdownMenuLabel>Colour</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={palette} onValueChange={(value) => setPalette(value as Palette)}>
          {PALETTES.map((item) => (
            <DropdownMenuRadioItem key={item.value} value={item.value}>
              <span
                aria-hidden="true"
                className="size-4 shrink-0 rounded-full border border-foreground/15"
                style={{ background: item.swatch }}
              />
              {item.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>

        <DropdownMenuSeparator />
        <DropdownMenuLabel>Titles</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={titleStyle} onValueChange={(value) => setTitleStyle(value as TitleStyle)}>
          {TITLE_STYLES.map((item) => (
            <DropdownMenuRadioItem key={item.value} value={item.value}>
              {item.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
