import { Link } from 'react-router'

export default function NotFound() {
  return (
    <div className="py-16 text-center">
      <p className="text-neutral-300">That page does not exist.</p>
      <Link to="/" className="mt-2 inline-block text-sm text-sky-400 hover:text-sky-300">
        Back to harnesses
      </Link>
    </div>
  )
}
