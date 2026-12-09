import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'

vi.mock('../pages/public/LandingPage', () => ({
  default: function LazyLandingPage() {
    return <h1>Your Campus, Connected</h1>
  },
}))

describe('App route chunks', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/')
  })

  it('shows an accessible loading state while the landing route loads', async () => {
    render(<App />)

    expect(screen.getByRole('status')).toHaveTextContent('Loading page...')
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: 'Your Campus, Connected',
      }),
    ).toBeInTheDocument()
  })
})
